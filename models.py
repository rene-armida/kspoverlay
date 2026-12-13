import dataset
from loguru import logger
from statemachine import StateChart, State
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlite3 import PrepareProtocol #, register_adapter

from flask import current_app, g

from copy import deepcopy
from datetime import datetime
from enum import StrEnum, Enum
from functools import total_ordering
from itertools import chain
from json import loads, dumps
from math import ceil, trunc
from re import fullmatch, compile
from sys import stderr
from uuid import uuid4, UUID

# priorities can be any int
DEFAULT_PRIORITY = 5
# mean altitude of Rhode above TSB in meters
RHODE_MEAN_ALT = 13338.2 * 1000 * 1000
HOMEWORLDS = ['Kerbin', 'Rhode', 'Lua']
STARS = ['Kerbol', 'The Sun', 'Sun', 'Tempus System Barycenter']

# burns must be at least this long, in secs, to change display
BURN_MINIMUM = 20.0
# switch view this many seconds before start of burn
BURN_START_COUNTDOWN = 10.0

# detect short UUIDs
SHORT_UUID_REGEX = compile('^([0-9a-f]{6})\\.\\.([0-9a-f]{6})$')

PROPELLANT_CODES = {
    'LiquidFuel': 'LF',
    'Oxidizer': 'Ox',
    'SolidFuel': 'SF',
    'ElectricCharge': 'EC',
    'XenonGas': 'Xe',
}

PROPELLANT_SORT = {
    # try to put earliest-consumed propellants first
    'SolidFuel': 1,
    'LiquidFuel': 5,
    'Oxidizer': 10,
    'XenonGas': 12,
    'ElectricCharge': 20,
}

# see https://realpython.com/python-rounding/#rounding-half-down
def round_half_down(n, decimals=0):
    multiplier = 10**decimals
    return ceil(n * multiplier - 0.5) / multiplier

def get_db(url=None, reset=False):
    '''
    return a Dataset instance.

    tries to cache the instance into the Flask app.
    '''
    if not url:
        url = current_app.config['db_file']

    if reset or 'db' not in g:
        g.db = dataset.connect(f'sqlite:///{url}')
        g.sessionmaker = sessionmaker(bind=g.db.engine)

    return g.db

def close_db():
    if 'session' in g:
        g.session.close()

    if 'db' in g:
        g.db.close()
        del g.db


# shared type conversions

def KTimeStamp_or_none(val):
    return val and KTimestamp(val) or None

def GameStatus_or_none(val):
    return val and GameStatus(val) or None

def int_or_none(val):
    return val and int(val) or None

def string_or_none(val):
    return val and str(val) or None

def float_or_none(val):
    return val and float(val) or None

def uuid_or_none(val):
    if not val:
        return None
    # let exceptions propagate from validation
    uuid = UUID(val)
    return str(uuid)

def json_obj_or_none(val):
    if not val:
        return None
    if isinstance(val, str):
        return loads(val)
    if isinstance(val, (dict, list)):
        return val
    raise ValueError


# custom errors

class ValidationError(Exception):
    def __init__(self, message):
        self.message = message

# uuid conventions

def short_uuid(uuid):
    if not uuid:
        return '?'
    return uuid[:6] + '..' + uuid[-6:]


# types

class KTimeParts:
    HOURS_PER_DAY = 6
    DAYS_PER_YEAR = 426
    SECS_PER_DAY = 60*60*HOURS_PER_DAY
    SECS_PER_YEAR = 60*60*HOURS_PER_DAY*DAYS_PER_YEAR
    SECS_PER_HOUR = 60*60

    def __init__(self, timestamp):
        '''
        break out timestamp (float) into attrs for year, day, etc.
        '''
        self.year = (timestamp // self.SECS_PER_YEAR)
        leftover = timestamp % self.SECS_PER_YEAR

        self.day = leftover // self.SECS_PER_DAY
        leftover = leftover % self.SECS_PER_DAY

        self.hour = leftover // (self.SECS_PER_HOUR)
        leftover = leftover % (self.SECS_PER_HOUR)

        self.minute = leftover // 60

        self.second = leftover % 60

@total_ordering
class KTimestamp:
    def __init__(self, time):
        '''
        time is either an int or float (time since epoch at game start),
        or a string 'YxDy HH:MM:SS'

        self.time is always float after
        '''
        if isinstance(time, KTimestamp):
            self.time = time.time
            return

        if time is None:
            raise ValueError('expected int or float, None provided')
        if isinstance(time, str):
            # dataset has an annoying behavior where it reads back 
            # strings of numbers, e.g. '1.0'
            try:
                time = float(time)
            except ValueError:
                # try again as a date string, e.g. 'Y1D001'
                time = self.parse(time)
        elif not isinstance(time, (float, int)):
            raise ValueError(f'unexpected type: {type(time)}')
        self.time = float(time)

    def __repr__(self):
        return '<' + self.__class__.__module__ + '.' + \
            self.__class__.__name__ + f'({self.time:0.0f})>'

    def as_datetime(self, separator=' '):
        timeparts = KTimeParts(self.time)
        timeparts.year += 1 # year starts at 1
        timeparts.day += 1 # same for day
        return f'Y{timeparts.year:n}D{timeparts.day:03n}{separator}{timeparts.hour:01n}:{timeparts.minute:02n}:{timeparts.second:02.0f}'

    @classmethod
    def parse(cls, datestring):
        '''
        'Y1D100 HH:MM:SS' -> int
        '''
        if datestring.isdigit():
            return cls(int(datestring))
        match = fullmatch(
            r'[yY](?P<year>\d+)[dD](?P<day>\d+)\s+(?P<hour>\d):(?P<minute>\d?\d):?(?P<second>\d?\d)?(?P<milisec>\.\d+)?',
            datestring)
        if not match:
            raise ValueError(f'unable to parse: {datestring}')
        # year and day start counting at 1
        yearnum = int(match.group('year')) - 1
        daynum = int(match.group('day')) - 1
        return (
            (yearnum * KTimeParts.SECS_PER_YEAR) +
            (daynum * KTimeParts.SECS_PER_DAY) + 
            (int(match.group('hour')) * KTimeParts.SECS_PER_HOUR) + 
            (int(match.group('minute')) * 60) + 
            (int(match.group('second'))) + 
            (float(match.group('milisec') or 0))
        )

    def timeparts(self):
        return KTimeParts(self.time)

    def __add__(self, other):
        other = KTimestamp(other)
        return self - (-other.time)

    def __sub__(self, other):
        other = KTimestamp(other)
        return KTimestamp(self.time - other.time)

    def __eq__(self, other):
        other = KTimestamp(other)
        return self.time == other.time

    def __lt__(self, other):
        other = KTimestamp(other)
        return self.time < other.time

    def as_interval(self, separator=' '):
        timeparts = KTimeParts(self.time)
        if timeparts.year > 0:
            # truncated format - don't show minutes and seconds
            return f'{timeparts.year:.0f}Y{separator}{timeparts.day:.0f}D{separator}{timeparts.hour:01.0f}H'

        fmt = r'{timeparts.hour:01.0f}:{timeparts.minute:02.0f}:{timeparts.second:02.0f}'
        if timeparts.day > 0:
            fmt = r'{timeparts.day:.0f}D{separator}' + fmt
        return fmt.format(**locals())

    def __conform__(self, protocol):
        '''
        make instances of this class adaptable to the database
        '''
        if protocol is PrepareProtocol:
            return self.time

#     @classmethod
#     def adapt(cls, ts):
#         return ts.time

# register_adapter(KTimestamp, KTimestamp.adapt)

class IDFieldMeta(type):
    '''
    ID field handling for Model objects.

    'IDFIELD' class attr is the field name for a uuid4.
    This defaults to 'uuid'

    Value of this field is generated if not provided.

    Two use cases: 
    1. generate an id and usually name it 'uuid'
    2. re-use an existing uuid for our primary key and id field (KSP uses UUIDs)
    '''
    def __new__(cls, name, bases, dct):
        if not dct.get('IDFIELD'):
            dct['IDFIELD'] = 'uuid'

        model_type = super().__new__(cls, name, bases, dct)

        return model_type

class Model(metaclass=IDFieldMeta):
    # class attrs
    # TABLENAME: database table name
    # JSON_TYPE_NAME: how to describe this type over the wire

    def __init__(self, row_obj):
        '''
        copy values from a Datasets row, and ensure a UUID is created
        '''
        for k, v in row_obj.items():
            setattr(self, k, v)
        if not hasattr(self, self.IDFIELD):
            setattr(self, self.id_field_name(), str(uuid4()))

    @classmethod
    def id_field_name(cls):
        return cls.IDFIELD

    def id_field_value(self):
        return getattr(self, self.IDFIELD)

    def __repr__(self):
        retval = super().__repr__()
        return retval[:-1] + ' (' + short_uuid(self.id_field_value()) + ')>'

    @classmethod
    def create_table(cls):
        '''
        create the database table storing rows of this type
        '''
        cls(cls.get_example_row()).save()
        cls.delete_all()

    @classmethod
    def get_example_row(cls):
        return {
            cls.id_field_name(): str(uuid4()),
        }

    @classmethod
    def iter_all(cls, **kwargs):
        db = get_db()
        return (cls(i) for i in db[cls.TABLENAME].all(**kwargs))

    @classmethod
    def count(cls, **kwargs):
        db = get_db()
        return db[cls.TABLENAME].count(**kwargs)

    @classmethod
    def get(cls, idval, **kwargs):
        '''
        retrieve by ID
        '''
        if not idval:
            raise ValueError('invalid / empty value')
        kwargs[cls.id_field_name()] = idval
        return cls.find_one(**kwargs)

    @classmethod
    def short_to_long(cls, idval):
        '''
        expand a short ID back to a long
        raise ValueError if we don't find exactly 1 match
        '''
        parts = SHORT_UUID_REGEX.match(idval)
        if not parts:
            raise ValueError(f"not a short UUID: {idval}")
        sql = f'''SELECT {cls.id_field_name()}
            FROM {cls.TABLENAME}
            WHERE {cls.id_field_name()} like '{parts[1]}%'
            AND {cls.id_field_name()} like '%{parts[2]}' '''
        db = get_db()
        result = db.query(sql)
        try:
            long_id = next(result)[cls.id_field_name()]
        except StopIteration:
            raise ValueError(f"no VesselLogs matching: {idval}")
        try:
            next(result)
        except StopIteration:
            # exactly 1 result found
            return long_id

        # no exception, means more than one result was found
        raise ValueError(f"more than one match for {idval}")

    @classmethod
    def find_one(cls, _none_if_missing=False, **kwargs):
        db = get_db()
        found = db[cls.TABLENAME].find_one(**kwargs)
        if not found:
            if _none_if_missing:
                return None
            raise ValueError(f'no matching record: {kwargs}')
        return cls(found)

    @classmethod
    def delete_all(cls, **filters):
        db = get_db()
        db[cls.TABLENAME].delete(**filters)

    def as_db_row(self):
        '''
        return a database row - a dict - for storage
        '''
        return {self.id_field_name(): self.id_field_value()}

    def save(self):
        db = get_db()
        db[self.TABLENAME].upsert(self.as_db_row(), [self.id_field_name()])

    def delete(self):
        db = get_db()
        del_filters = {self.id_field_name(): self.id_field_value()}
        db[self.TABLENAME].delete(**del_filters)

    def as_json_dict(self):
        '''
        turn into a dict with all contents serializable for JSON.

        Uses as_db_row, which isn't great when transforms are run
        during the init, e.g. splitting a list stored as a string.
        '''
        val = self.as_db_row()
        val['type'] = self.JSON_TYPE_NAME
        val['url'] = f'/{self.JSON_TYPE_NAME}/{self.id_field_value()}'
        return val

# data model notes
# Mission 1:* Vessel
# Vessel 1:* VesselLog
# Vessel contains state machine for individual vessels
# but the overall "progress" as shown on screen is owned by Mission
# VesselLog is a log, many entries for each Vessel
# Vessels get associated with a Mission via Matchers
# once associated, that association isn't updated
# this is usually ok - most vehicles are part of only one mission, 
# and then that mission gets archived
# archived missions aren't relevant to matching

# 'display' is the view that the frontend should show
# it is determined by:
# - a vessel gets matched to a mission


class Mission(Model):
    TABLENAME = 'mission'
    JSON_TYPE_NAME = 'mission'

    def __init__(self, row_obj):
        '''
        archived defaults to False
        '''
        super().__init__(row_obj)
        self._start = KTimestamp(row_obj['start'])
        self.name = row_obj['name']
        self.steps = row_obj.get('steps', [])
        if self.steps == '':
            self.steps = []
        if isinstance(self.steps, str):
            self.steps = self.steps.split(';')
        self.cur_step = row_obj.get('cur_step', 0)
        self.archived = row_obj.get('archived', False)

    def __repr__(self):
        retval = super().__repr__()
        return retval[:-1] + ' (' + self.name + ')>'

    @property
    def start(self):
        return self._start

    @start.setter
    def start(self, val):
        # TODO Remove, already storing KTimestamp
        self._start = KTimestamp(val)

    def as_db_row(self):
        return super().as_db_row() | {
            'start': self._start.time, # stored as a number
            'name': self.name,
            'steps': ';'.join(self.steps),
            'cur_step': self.cur_step,
            'archived': bool(self.archived),
        }

    def as_json_dict(self):
        vals = super().as_json_dict()
        vals['steps'] = self.steps
        return vals

    @classmethod
    def by_start(cls):
        return cls.iter_all(order_by='start')

    @classmethod
    def get_example_row(cls):
        return super().get_example_row() | {
            'start': 1,
            'name': 'm',
            'steps': 's1;s2',
            'cur_step': 0,
            'archived': False,
        }

    @property
    def prev_step_text(self):
        if self.cur_step == 0:
            return ''
        return self.steps[self.cur_step - 1]

    @property
    def cur_step_text(self):
        if self.steps:
            return self.steps[self.cur_step]
        return ''
    
    @property
    def next_step_text(self):
        if self.cur_step >= len(self.steps) - 1:
            return ''
        return self.steps[self.cur_step + 1]

class MatchFunction:
    '''
    returned by Matcher.match_functions

    Callable, returns True if provided Update matches.
    '''
    def __init__(self, mission_uuid, priority, params):
        self.mission_uuid = mission_uuid
        self.priority = priority
        self.params = params

    def __call__(self, update):
        is_match = True # require all present filters to match
        vessel_name = self.params.get('vessel_name')
        if vessel_name:
            is_match = is_match and bool(fullmatch(vessel_name, update.vessel_name))
        soi_name = self.params.get('soi_name')
        if soi_name:
            is_match = is_match and (update.soi_name == soi_name)
        return is_match

    def __repr__(self):
        retval = super().__repr__()
        return retval[:-1] + \
            ' (mission_uuid=' + repr(self.mission_uuid) + \
            ', params=' + repr(self.params).replace('{', '{{').replace('}', '}}') + \
            ', priority=' + repr(self.priority) + ')>'

class Matcher(Model):
    TABLENAME = 'matcher'
    JSON_TYPE_NAME = 'matcher'
    # has: mission_uuid, vessel_name, soi_name

    def __init__(self, row_obj):
        super().__init__(row_obj)
        self.mission_uuid = row_obj['mission_uuid']
        self.vessel_name = row_obj.get('vessel_name')
        self.soi_name = row_obj.get('soi_name')
        self.priority = row_obj.get('priority') or DEFAULT_PRIORITY

        if not any([self.vessel_name, self.soi_name]):
            raise ValueError('must provide one of vessel_name, soi_name')

    def __repr__(self):
        retval = super().__repr__()
        return retval[:-1] + ' (vessel_name=' + repr(self.vessel_name) + \
            ', soi_name=' + repr(self.soi_name) + ')>'


    def as_db_row(self):
        db_row = super().as_db_row()
        db_row.update({
            'mission_uuid': self.mission_uuid,
            'vessel_name': self.vessel_name,
            'soi_name': self.soi_name,
            'priority': self.priority,
        })
        return db_row

    @classmethod
    def match_functions(cls):
        '''
        yield MatchFunctions for each valid Matcher
        Matchers go invalid once their associated Mission is archived,
        or if their Mission is missing (orphaned).
        '''
        db = get_db()
        for row in db.query('''
                SELECT 
                    matcher.mission_uuid,
                    matcher.vessel_name,
                    matcher.soi_name,
                    matcher.priority
                FROM
                    matcher INNER JOIN mission
                    ON matcher.mission_uuid = mission.uuid
                WHERE
                    mission.archived = 0
                ORDER BY
                    matcher.priority ASC'''):
            yield MatchFunction(
                row['mission_uuid'],
                row['priority'],
                {
                    'vessel_name': row['vessel_name'],
                    'soi_name': row['soi_name'],
                },
            )

    @classmethod
    def iter_all(cls, **kwargs):
        if 'order_by' not in kwargs:
            kwargs['order_by'] = 'priority'
        return super().iter_all(**kwargs)

    @classmethod
    def get_example_row(cls):
        return {
            'mission_uuid': str(uuid4()),
            'vessel_name': 'v',
            'soi_name': 's',
            'priority': 1,
        } | super().get_example_row()

# class MissionTransitionListener:
#     def after_transition(self, event, source, target):
#         logger.warning(f"mission transition {source.id} -> {target.id}")
#         raise Exception("below isn't being called; g isn't populated")
#         if getattr(g, 'mission_uuid'):
#             VesselLog.record(g.mission_uuid, g.in_game_time, target.id)


class VesselLog(Model):
    '''
    Log of mission state machine transitions for individual Vessels.

    in_game_time is the earliest that the vessel reached that milestone
    this allows for rollbacks checking IGT.

    This is a mapping table. Vessel is mapped to two different things:
    1. a 'progress' value of VesselMachine state
    2. a Mission via 'mission_uuid'

    save() is disabled to make rows const. record adds new rows and
    prunes duplicates.

    Because we have two mappings, it's possible for those to change 
    independently; e.g. we first map to a VesselMachine, and later to 
    a Mission. We handle this by adding another row.
    '''
    TABLENAME = 'vessel_log'
    
    def __init__(self, row_obj):
        if any(
                not row_obj.get(i) for i in 
                ['vessel_id', 'in_game_time', 'progress']):
            raise ValueError('missing some required args')
        super().__init__(row_obj)
        self.vessel_id = row_obj['vessel_id']
        self.in_game_time = KTimestamp(row_obj['in_game_time'])
        self.progress = row_obj['progress']
        self.mission_uuid = uuid_or_none(row_obj.get('mission_uuid'))
        self.vessel_name = row_obj['vessel_name']

    def save(self):
        '''
        override and disable; direct to record instead
        '''
        raise Exception('use VesselLog.record instead')

    @classmethod
    def create_table(cls):
        '''
        override base class to avoid save(); use a slightly different strat
        '''
        table = get_db()[cls.TABLENAME]
        table.upsert({
                cls.id_field_name(): str(uuid4()),
                'vessel_id': str(uuid4()),
                'progress': 'prelaunch',
                'in_game_time': 1.0,
                'mission_uuid': str(uuid4()),
                'vessel_name': 'abcd',
            }, [cls.id_field_name()])
        table.delete()

    @classmethod
    def short_to_long(cls, short_uuid):
        '''
        some extra work for the mapping table version
        '''
        with get_db() as tx:
            results = tx.query(f'''SELECT DISTINCT vessel_id
                FROM vessel_log 
                WHERE vessel_id LIKE '{short_uuid[:6]}%' ''')
            try:
                first = next(results)
            except StopIteration:
                raise ValueError(f"no matches for {short_uuid}")

            try:
                next(results)
                raise ValueError(f"more than one result for {short_uuid}")
            except StopIteration:
                pass
            return first['vessel_id']

    @classmethod
    def insert(cls, vessel_id, in_game_time, progress, vessel_name, mission_uuid=None):
        '''
        associate mission and progress at igt. all args are required.

        try to avoid duplicate records. Note we're not using transactions.
        '''
        if any(not i for i in [vessel_id, in_game_time, progress]):
            raise ValueError(f'invalid args: {vessel_id}, {in_game_time}, {progress}')

        # mission_kwargs = {'mission_uuid': mission_uuid} if \
        #     mission_uuid else {}
        # # found = cls.find_one(
        #     vessel_id=vessel_id,
        #     progress=progress,
        #     in_game_time={'<=': in_game_time},
        #     _none_if_missing=True,
        #     **mission_kwargs)
        # if found:
        #     # this transition has a duplicate at the same or earlier time
        #     # we don't need to add a new row
        #     return

        get_db()[cls.TABLENAME].insert({
                cls.id_field_name(): str(uuid4()),
                'vessel_id': vessel_id,
                'progress': progress,
                'in_game_time': KTimestamp(in_game_time).time,
                'mission_uuid': mission_uuid,
                'vessel_name': vessel_name,
            }, [cls.id_field_name()])

    @classmethod
    def by_vessel(cls, vessel_id, in_game_time):
        '''
        all VesselLog objects up to specified IGT
        '''
        return cls.iter_all(
            vessel_id=vessel_id,
            in_game_time={'<=': KTimestamp(in_game_time).time},
            order_by=['-in_game_time'])

    @classmethod
    def most_recent(cls, vessel_id, in_game_time):
        '''
        return VesselLog with in_game_time LTE that provided
        '''
        return cls.find_one(
            vessel_id=vessel_id,
            in_game_time={'<=': KTimestamp(in_game_time).time},
            _none_if_missing=True,
            order_by=['-in_game_time'])

    def get_Mission(self):
        '''
        try to return associated Mission object
        '''
        if not self.mission_uuid:
            return None
        return Mission.get(self.mission_uuid)

        
class Display(StrEnum):
    STANDBY = 'standby'
    FLIGHT = 'flight'
    PRELAUNCH = 'prelaunch'
    LAUNCH = 'launch'
    EDL = 'edl'
    BURN = 'burn'

class VesselMachine(StateChart):
    '''
    state machine for Vessel progress, used to pick a display.

    A display is the overlay mode. It shows a particular set of info
    relevant to the current gameplay.

    The state machine helps us determine which display is relevant.
    It's necessary to know which states we've seen in the past, in
    order to make sense of this.

    Seeing a vessel for the first time means we have to make a
    guess as to where we are on the timeline.

    There is no final state. That's because of how our missions
    utilize shared vehicles, like freighters and crew returners.
    '''
    # states
    prelaunch = State(initial=True) # display's mission name, MET, tonnage, etc.
    launch = State() # launch graphs while ascending, could be from a distant body
    orbit = State() # could be around the homeworld, refueling, or the destination
    edl = State() # trying to land, different set of graphs from launch
    landed = State() # on surface of a body, don't display anything
    burn = State() # executing a maneuver node

    # chart
    advance = (
        prelaunch.to(launch, cond="up_or_down")
        | launch.to(orbit, cond="in_orbit") 
        | orbit.to(edl, cond="up_or_down") 
        | orbit.to(burn, cond="start_burn")
        | edl.to(landed, cond="on_surface")
        | landed.to(launch, cond="up_or_down")
        | burn.to(orbit, cond="end_burn")
    )

    # TODO allow launch->burn->launch,
    # launch->burn->orbit, and edl->burn->edl
    # these happen during corrections and landing inclination changes
    # right now these will just not show the burn display, that's ok

    # listeners
    # listeners = [MissionTransitionListener]
    
    def up_or_down(self, update=None, **kwargs):
        # FIXME: SUB_ORBITAL applies early when a transfer
        # goes dirctly into atmo, might not be a problem
        return update.situation in [Situation.FLYING, Situation.SUB_ORBITAL]

    def in_orbit(self, update=None, **kwargs):
        return update.situation in [Situation.ORBITING, Situation.ESCAPING]

    def on_surface(self, update=None, **kwargs):
        return update.situation in [Situation.LANDED, Situation.DOCKED, Situation.SPLASHED]

    def start_burn(self, update=None, **kwargs):
        return (
            update.has_node and
            update.node_duration > BURN_MINIMUM and
            update.in_game_time >= update.node_start - BURN_START_COUNTDOWN and
            update.in_game_time < update.node_end)

    def end_burn(self, update=None, **kwargs):
        return (
            not update.has_node or
            update.in_game_time < update.node_start - BURN_START_COUNTDOWN)

    @classmethod
    def guess_state(cls, update):
        '''
        return new instance without prior context
        '''
        if update.situation == Situation.PRELAUNCH:
            return cls.prelaunch.id
        elif update.situation in [Situation.FLYING, Situation.SUB_ORBITAL]:
            # we always guess EDL over launch because (1) prelaunch
            # always guarantees we can differentiate a fresh craft
            # (2) we usually revert and/or reload after a failed
            # landing (3) some of those quicksaves are right after
            # the retro deorbit burn. Failed ascents usually revert
            # to the surface, which we can uniquely identify
            return cls.edl.id
        elif update.situation in [Situation.LANDED, Situation.SPLASHED]:
            return cls.landed.id
        return cls.orbit.id

class Situation(StrEnum):
    '''
    See https://anatid.github.io/XML-Documentation-for-the-KSP-API/class_vessel.html#acea90b73d9b4523383503ec82f2f63bb
    '''
    LANDED = 'LANDED'
    SPLASHED = 'SPLASHED'
    PRELAUNCH = 'PRELAUNCH'
    FLYING = 'FLYING'
    SUB_ORBITAL = 'SUB_ORBITAL'
    ORBITING = 'ORBITING'
    ESCAPING = 'ESCAPING'
    DOCKED = 'DOCKED'

class Update(Model):
    '''
    Ephemeral data sent from the game with latest info on the scene.

    Updates are sent from the plugin in the game on a periodic basis.
    This can quickly balloon in size and store large numbers of records,
    but only the most recent is important.
    '''
    TABLENAME = 'update'
    JSON_TYPE_NAME = 'update'

    def __init__(self, row_obj):
        '''
        apply type coercion according to ATTRS while copying from row_obj
        '''
        super().__init__(row_obj)
        self.irl_time = row_obj['irl_time']
        self.in_game_time = KTimestamp(row_obj.get('in_game_time'))
        self.scene = string_or_none(row_obj.get('scene'))
        self.paused = bool(row_obj.get('paused'))
        self.soi_name = string_or_none(row_obj.get('soi_name'))
        self.vessel_id = string_or_none(row_obj.get('vessel_id'))
        self.vessel_name = string_or_none(row_obj.get('vessel_name'))
        self.situation = Situation(row_obj.get('situation'))
        self.last_stage_num = row_obj.get('last_stage_num')
        self.dv_last_stage = float_or_none(row_obj.get('dv_last_stage'))
        self.total_mass = float_or_none(row_obj.get('total_mass'))
        # accel and total_thrust don't always agree;
        # when throttled down, accel is accurate
        self.acceleration = float_or_none(row_obj.get('acceleration'))
        if not self.acceleration:
            self.total_thrust = 0
        else:
            self.total_thrust = float_or_none(row_obj.get('total_thrust'))
        self.pitch = float_or_none(row_obj.get('pitch'))
        self.roll = float_or_none(row_obj.get('roll'))
        self.heading = float_or_none(row_obj.get('heading'))
        self.static_pressure = float_or_none(row_obj.get('static_pressure'))
        self.altitude_sea_level = float_or_none(row_obj.get('altitude_sea_level'))
        self.altitude_terrain = float_or_none(row_obj.get('altitude_terrain'))
        self.velocity_h = float_or_none(row_obj.get('velocity_h'))
        self.velocity_v = float_or_none(row_obj.get('velocity_v'))
        self.velocity_obt = float_or_none(row_obj.get('velocity_obt'))
        self.velocity_srf = float_or_none(row_obj.get('velocity_srf'))
        self.node_duration = float_or_none(row_obj.get('node_duration'))
        self.node_time = KTimeStamp_or_none(row_obj.get('node_time'))
        self.node_magnitude = float_or_none(row_obj.get('node_magnitude'))
        self.propellants = json_obj_or_none(row_obj['propellants'])
        self.engines = json_obj_or_none(row_obj['engines'])

    @classmethod
    def get_example_row(cls):
        return {
            # in the same order as reported by the plugin
            'irl_time': datetime.now().astimezone(),
            'in_game_time': 1.0,
            'scene': 'FLIGHT',
            'paused': False,
            'soi_name': 's',
            'vessel_id': str(uuid4()),
            'vessel_name': 'v',
            'situation': Situation.ORBITING,
            'last_stage_num': 2,
            'dv_last_stage': 1.0,
            "total_mass": 12.204,
            "total_thrust": 250,
            "acceleration": 20.485,
            'pitch': 1.0,
            'roll': 1.0,
            'heading': 1.0,
            'static_pressure': 0,
            'altitude_sea_level': 1.0,
            'altitude_terrain': 1.0,
            "velocity_h": 2695.458,
            "velocity_v": 72.133,
            "velocity_obt": 2901.523,
            "velocity_srf": 2696.423,
            'node_duration': 1.0,
            'node_time': 1.0,
            'node_magnitude': 1.0,
            'propellants': '{"propellants": [{"name": "LiquidFuel", "mass": 0.027, "capacity": 3.6}, {"name": "Oxidizer"\
, "mass": 0.033, "capacity": 4.4}], "engines": [{"name": "RE-L10 \"Poodle\" Liquid Fuel Engine", "thr\
ust": 250, "isp": 350, "qty": 1, "qtyActive": 1, "propellants": ["LiquidFuel", "Oxidizer"]}]}',
            "engines": '[{"name": "RE-L10 \"Poodle\" Liquid Fuel Engine", "thrust": 250, "isp": 350, "qty": 1, "qtyActive": 1, "propellants": ["LiquidFuel", "Oxidizer"]}]',
        } | super().get_example_row()

    def __lt__(self, other):
        return self.irl_time < other.irl_time

    def save(self):
        '''
        override: only save the latest info; db singleton
        '''
        table = get_db()[self.TABLENAME]

        # delete all records
        table.delete()

        # insert this record. this assumes records always arrive in chrono order
        table.insert(self.as_db_row())


    def as_db_row(self):
        db_row = super().as_db_row()
        db_row.update({
            'irl_time': self._irl_time,
            'in_game_time': self.in_game_time.time if self.in_game_time else None,
            'scene': self.scene,
            'paused': self.paused,
            'soi_name': self.soi_name,
            'vessel_id': self.vessel_id,
            'vessel_name': self.vessel_name,
            'situation': self.situation,
            'last_stage_num': self.last_stage_num,
            'dv_last_stage': self.dv_last_stage,
            'total_mass': self.total_mass,
            'total_thrust': self.total_thrust,
            'acceleration': self.acceleration,
            'pitch': self.pitch,
            'roll': self.roll,
            'heading': self.heading,
            'static_pressure': self.static_pressure,
            'altitude_sea_level': self.altitude_sea_level,
            'altitude_terrain': self.altitude_terrain,
            'velocity_h': self.velocity_h,
            'velocity_v': self.velocity_v,
            'velocity_obt': self.velocity_obt,
            'velocity_srf': self.velocity_srf,
            'node_duration': self.node_duration,
            'node_time': self.node_time.time if self.node_time else None,
            'node_magnitude': self.node_magnitude,
            'propellants': dumps(self.propellants) if self.propellants else None,
            'engines': dumps(self.engines) if self.engines else None,
        })
        return db_row

    def as_json_dict(self):
        '''
        add some fields to help the front-end
        '''
        return super().as_json_dict() | {
            'propellants': self.propellants,
            'engines': self._engines_display(),
            'propellants': self._propellants_display(),
            'in_game_time_text': self.in_game_time.as_datetime() if self.in_game_time else None,
        }

    def _engines_display(self):
        '''
        annotated engines info
        '''
        retval = []

        # sort by thrust
        for engine in sorted(self.engines, key=lambda x: x["thrust"] * x["qtyActive"], reverse=True):
            annotated = deepcopy(engine)
            ename = engine["name"]
            if '"' in ename:
                # cutoff everything after second quotes
                ename = ename[:ename.index('"', ename.index('"')+1)+1]
            
            annotated['name'] = ename
            annotated['propellants'] = [
                PROPELLANT_CODES[prop_name] for prop_name 
                in engine['propellants']]

            if self.total_thrust > 0:
                annotated['thrust_fill'] = trunc(
                    round_half_down(
                        (engine["thrust"] * engine["qtyActive"]) / self.total_thrust, decimals=3) * 10**2)
            else:
                annotated['thrust_fill'] = 0
            retval.append(annotated)
        return retval

    def _propellants_display(self):
        '''
        annotated propellant info
        '''
        retval = []
        # try to put earliest-consumed propellants first
        for propellant in sorted(self.propellants, key=lambda x: PROPELLANT_SORT[x["name"]]):
            annotated = deepcopy(propellant)

            pname = PROPELLANT_CODES[propellant["name"]]
            annotated['name'] = pname

            if annotated['capacity']:
                annotated['fill'] = trunc(
                    round_half_down(annotated['mass'] / annotated['capacity'], decimals=3) * 10**2)
            else:
                annotated['fill'] = 0


            annotated['mass_short'] = round_half_down(annotated['mass'], decimals=1)

            retval.append(annotated)
        return retval

    @property
    def irl_time(self):
        return self._irl_time

    @irl_time.setter
    def irl_time(self, val):
        '''
        accept floats and ints directly, otherwise parse
        '''
        # if isinstance(val, (float, int)):
            # TODO: remove this? shouldn't happen
            # raise ValueError('use datetimes instead')
        if isinstance(val, str):
            self._irl_time = datetime.fromisoformat(val).astimezone()
            return
        
        if not isinstance(val, datetime):
            raise ValueError(f'expected datetime, got: {type(val)}')
        self._irl_time = val.astimezone()

    
    @classmethod
    def get_latest(cls):
        try:
            return cls.find_one(order_by='-irl_time')
        except ValueError:
            return None

    @classmethod
    def put_latest(cls, vals):
        update = Update(vals)
        should_save = False
        
        # remove future rows
        # this can happen if the playback reverts
        VesselLog.delete_all(
            vessel_id=update.vessel_id,
            in_game_time={'>': update.in_game_time.time})
        
        # VesselLog is a const mapping table
        # const in that we add rows instead of updating old ones
        # each row maps to both VesselMachine via 'progress'
        # and a Mission in 'mission_uuid'
        # we evaluate if any changes require a new row
        # 'should_save' is a dirty flag; mark true if we need a new row
        # we go through blocks of tests to determine 'should_save'
        # also produce side effects:
        # - 'orig_progress' - value before attempting state machine change
        # - 'orig_mission_uuid' - for detecting mission changes
        # - 'mission_uuid' - after validating mission isn't archived

        vessel = VesselLog.most_recent(update.vessel_id, update.in_game_time)
        mission_uuid = None
        if vessel:
            orig_progress = vessel.progress
            orig_mission_uuid = vessel.mission_uuid
            if vessel.mission_uuid:
                # implementation note:
                # we could use custom SQL to outer join VesselLog and Mission
                # a few attempts shows that getting the join clause right,
                # to filter out archived missions while also allowing
                # unassociated VesselLog rows, is hard.
                # we eat the cost of a second SELECT.
                m = Mission.get(vessel.mission_uuid)
                mission_uuid = None if m.archived else vessel.mission_uuid
        else:
            should_save = True
            orig_progress = VesselMachine.guess_state(update)
            orig_mission_uuid = None
            logger.warning(f'previously-unseen vessel; state guessed: {orig_progress}', vessel_id=update.vessel_id)
            mission_uuid = None
            
        if not mission_uuid:
            # vessel hasn't been associated with a mission, do matcher search
            # note: match_functions excludes matchers for archived missions
            for matcher in Matcher.match_functions():
                if matcher(update):
                    try:
                        mission = Mission.get(matcher.mission_uuid)
                    except ValueError as root_exc:
                        # explain this ValueError to be helpful
                        raise ValueError(f'mission {matcher.mission_uuid} referenced by matcher {matcher.id_field_value()} does not exist') from root_exc
                    mission_uuid = mission.id_field_value()
                    should_save = True
                    logger.warning(
                        f'associating vessel with mission via {matcher}', 
                        vessel_id=update.vessel_id, 
                        mission_uuid=mission_uuid)
                    break

        # detect changes in mission association
        if orig_mission_uuid != mission_uuid:
            logger.warning(f"vessel mission {short_uuid(orig_mission_uuid)} -> {short_uuid(mission_uuid)}")
            should_save = True

        with logger.contextualize(
                mission_uuid=mission_uuid, vessel_id=update.vessel_id):
            # TODO these were removed when we stopped using callbacks via state machine
            # because that was hard to make work
            # g.mission_uuid = vessel.mission_uuid
            
            # attempt state machine transition
            vm = VesselMachine()
            vm.current_state_value = orig_progress
            vm.advance(update=update)
            if vm.current_state_value != orig_progress:
                should_save = True
                # TODO move this to a callback via state machine listener
                logger.warning(f"vessel transition {orig_progress} -> {vm.current_state_value}")

            if should_save:
                # at least one change, save a new row
                VesselLog.insert(
                    update.vessel_id,
                    update.in_game_time,
                    vm.current_state_value,
                    update.vessel_name,
                    mission_uuid=mission_uuid)
        update.save()
        return bool(mission_uuid)

    @property
    def has_node(self):
        return all([self.node_time, self.node_magnitude, self.node_duration])

    @property
    def node_start(self):
        '''
        node midpoint offset by half the burn duration
        '''
        return KTimestamp(self.node_time - (self.node_duration / 2))

    @property
    def node_end(self):
        '''
        same as node_start, but the other end.
        node_end - node_start should be node_duration
        '''
        return KTimestamp(self.node_time + (self.node_duration / 2))

    def get_VesselLog(self):
        '''
        try to return associated VesselLog object
        '''
        return VesselLog.most_recent(self.vessel_id, self.in_game_time)

