from fixtures import *

import models
from pytest import fixture, mark

import kspoverlay

from copy import deepcopy
from datetime import datetime, UTC, timedelta
from time import time
from uuid import UUID, uuid4

@mark.parametrize(
    "test_input,expected",
    [
        (0,                             "Y1D001 0:00:00"),
        (1,                             "Y1D001 0:00:01"),
        (60,                            "Y1D001 0:01:00"),
        (121,                           "Y1D001 0:02:01"),
        ((60 * 60 * 6 * 100) + 1,       "Y1D101 0:00:01"),
        ((60 * 60 * 6 * 427),           "Y2D002 0:00:00"),
        ((60 * 60 * 6),                 "Y1D002 0:00:00"),
        (((60 * 60 * 6) - 2),           "Y1D001 5:59:58"),
        ((60 * 60 * 6 * 426 * 10) + 1,  "Y11D001 0:00:01"),
    ])
def test_KTimestamp_asdatetime(app_ctx, test_input, expected):
    ts = models.KTimestamp(test_input)
    assert ts.as_datetime() == expected

def test_KTimestamp_asdatetime_separator(app_ctx):
    ts = models.KTimestamp(1)
    assert ts.as_datetime(separator='|') == 'Y1D001|0:00:01'

def test_KTimestamp_sub(app_ctx):
    t1 = models.KTimestamp(100) - models.KTimestamp(40)
    assert t1.time == 60

    t2 = models.KTimestamp(100) - 40
    assert t2.time == 60

def test_KTimestamp_add(app_ctx):
    t1 = models.KTimestamp(100) + models.KTimestamp(40)
    assert t1.time == 140

    t2 = models.KTimestamp(100) + 40
    assert t2.time == 140

def test_KTimestamp_total_ordering(app_ctx):
    '''
    exercise generated comparisons like >=
    '''
    small, large = models.KTimestamp(3), models.KTimestamp(5)
    assert large >= small
    assert small <= large


@mark.parametrize(
    "test_input,expected",
    [
        (0,                             "0:00:00"),
        (1,                             "0:00:01"),
        (60,                            "0:01:00"),
        (121,                           "0:02:01"),
        ((60 * 60 * 6 * 100) + 1,       "100D 0:00:01"),
        ((60 * 60 * 6 * 427),           "1Y 1D 0H"),
        ((60 * 60 * 6),                 "1D 0:00:00"),
        (((60 * 60 * 6) - 2),           "5:59:58"),
        ((60 * 60 * 6 * 426 * 10) + 1,  "10Y 0D 0H"),
    ])
def test_KTimestamp_asinterval(app_ctx, test_input, expected):
    ts = models.KTimestamp(test_input)
    assert expected == ts.as_interval()

@mark.parametrize(
    "test_input,expected",
    [
        ('Y1D001 0:00:00',   0),
        ('Y1D1 0:00:00',     0),
        ('Y1D2 0:00:00',     models.KTimeParts.SECS_PER_DAY),
        ('Y2D001 0:00:00',   models.KTimeParts.SECS_PER_YEAR),
        ('Y1D2 0:01:02',     models.KTimeParts.SECS_PER_DAY + 62),
        ('Y1D1 0:00:00.123', 0.123),
        ('Y1D1 0:00:00.1',   0.1), # diff precision
    ])
def test_KTimestamp_parse(app_ctx, test_input, expected):
    actual = models.KTimestamp.parse(test_input)
    assert expected == actual

def test_Model_idmeta_defaults(app_ctx):
    class TestModel(models.Model):
        TABLENAME='test_model'
        def __init__(self, rowobj):
            super().__init__(rowobj)
            self.attr1 = rowobj['attr1']

        def as_db_row(self):
            return {
                'attr1': self.attr1
            } | super().as_db_row()

    tm1 = TestModel({'attr1': 'hi'})
    tm2 = TestModel({'attr1': 'bye'})
    tm2.save()
    assert 'uuid' == tm1.id_field_name()
    assert UUID(tm1.id_field_value())
    assert 'hi' == tm1.attr1

    tm1.save()
    tm1 = TestModel.get(tm1.id_field_value())
    assert 'hi' == tm1.attr1

    tm2 = TestModel.get(tm2.id_field_value())
    assert 'bye' == tm2.attr1
    assert tm2.id_field_value() != tm1.id_field_value()

def test_Model_idmeta_external(app_ctx):
    class TestExtModel(models.Model):
        IDFIELD='ext_id'
        TABLENAME='test_ext_model'
        def __init__(self, rowobj):
            super().__init__(rowobj)
            self.attr1 = rowobj['attr1']

        def as_db_row(self):
            return {
                'attr1': self.attr1
            } | super().as_db_row()

    id1, id2 = str(uuid4()), str(uuid4())
    tm1 = TestExtModel({'ext_id': id1, 'attr1': 'hi'})
    tm2 = TestExtModel({'ext_id': id2, 'attr1': 'bye'})
    tm2.save()
    assert 'ext_id' == tm1.id_field_name()
    assert UUID(tm1.id_field_value())
    assert 'hi' == tm1.attr1

    tm1.save()
    tm1 = TestExtModel.get(tm1.id_field_value())
    assert 'hi' == tm1.attr1

    tm2 = TestExtModel.get(tm2.id_field_value())
    assert 'bye' == tm2.attr1
    assert tm2.id_field_value() != tm1.id_field_value()

    tm3 = TestExtModel({'attr1': 'generated id'})
    tm3.save()
    tm3 = TestExtModel.get(tm3.id_field_value())
    assert 'generated id' == tm3.attr1
    assert UUID(tm3.id_field_value())


def test_Mission_saveload(app_ctx):
    m1 = models.Mission({"name": "M1", "start": 123})
    assert m1.start.as_datetime() == "Y1D001 0:02:03"
    m1.save()

    # ensure the same values are available after load
    m1 = models.Mission.find_one(name="M1")
    assert m1.name == "M1"
    assert m1.start.as_datetime() == "Y1D001 0:02:03"

def test_Mission_as_json_dict(app_ctx):
    m1 = models.Mission({"name": "M1", "start": 123})
    m1.save()

    m1 = models.Mission.find_one(name='M1')
    actual = m1.as_json_dict()
    assert {
        'uuid': m1.uuid,
        'type': 'mission',
        'url': f'/mission/{m1.uuid}',
        'name': 'M1',
        'start': 123.0,
        'archived': False,
        'cur_step': 0,
        'steps': [],
    } == actual

def _update_vals(vessel_name, soi_name, **kwargs):
    epoch = datetime.fromisoformat('2026-11-19T07:31:22.406822-08:00')
    if 'in_game_time' in kwargs:
        diff = kwargs['in_game_time']
        if not isinstance(diff, timedelta):
            # reminder to ourselves when reverting
            raise ValueError('specify in_game_time using timedelta')
        kwargs['irl_time'] = epoch + diff
        kwargs['in_game_time'] = diff.total_seconds()
    else:
        now = datetime.now().astimezone()
        diff = now - epoch
        kwargs['irl_time'] = epoch + diff
        kwargs['in_game_time'] = diff.total_seconds()
    kwargs['vessel_name'] = vessel_name
    kwargs['soi_name'] = soi_name
    return kwargs

def _update(vessel_name, soi_name, **kwargs):
    return models.Update(_update_vals(vessel_name, soi_name, **kwargs))

def test_VesselMachine():
    vm = models.VesselMachine()
    assert vm.configuration_values[0] == 'prelaunch'
    vm.advance(_update('test', 'Kerbin', situation='FLYING'))
    assert vm.configuration_values[0] == 'launch'
    # second update succeeds and doesn't change anything
    vm.advance(_update('test', 'Kerbin', situation='FLYING'))
    assert vm.configuration_values[0] == 'launch'
    # invalid transition is ignored
    vm.advance(_update('test', 'Eeloo', situation='LANDED'))
    assert vm.configuration_values[0] == 'launch'
    # valid transition accepted
    vm.advance(_update('test', 'Kerbin', situation='ORBITING'))
    assert vm.configuration_values[0] == 'orbit'
    # start a burn
    node_time = 15000.0
    node_duration = 600.0
    vm.advance(_update(
        'test',
        'Kerbin',
        in_game_time=timedelta(seconds=100.0),
        situation='ORBITING',
        node_time=node_time,
        node_magnitude=3000.0,
        node_duration=node_duration))
    # too early
    assert vm.configuration_values[0] == 'orbit'
    # just outside of half burn + padding time
    ts = node_time - (node_duration/2) - models.BURN_START_COUNTDOWN - 1
    vm.advance(_update(
        'test',
        'Kerbin',
        in_game_time=timedelta(seconds=ts),
        situation='ORBITING',
        node_time=node_time,
        node_magnitude=3000.0,
        node_duration=node_duration))
    assert vm.configuration_values[0] == 'orbit'
    # just inside
    ts = node_time - (node_duration/2) - models.BURN_START_COUNTDOWN + 1
    vm.advance(_update(
        'test',
        'Kerbin',
        in_game_time=timedelta(seconds=ts),
        situation='ORBITING',
        node_time=node_time,
        node_magnitude=3000.0,
        node_duration=node_duration))
    assert vm.configuration_values[0] == 'burn'
    # inside the padding on the other end of the burn
    ts = node_time + (node_duration/2) + 5
    vm.advance(_update(
        'test',
        'Kerbin',
        in_game_time=timedelta(seconds=ts),
        situation='ORBITING',
        node_time=node_time,
        node_magnitude=3000.0,
        node_duration=node_duration))
    assert vm.configuration_values[0] == 'burn'

    # copy the state machine, let's test two endings
    vm2 = deepcopy(vm)

    # ending 1: node is cleared, no future nodes
    ts = node_time + (node_duration/2) + models.BURN_START_COUNTDOWN + 1
    vm.advance(_update(
        'test',
        'Kerbin',
        in_game_time=timedelta(seconds=ts),
        situation='ORBITING'))
    assert vm.configuration_values[0] == 'orbit'

    # ending 2: future node is outside start window
    vm2.advance(_update(
        'test',
        'Kerbin',
        in_game_time=timedelta(seconds=ts),
        situation='ORBITING',
        node_time=ts + 100000.0,
        node_magnitude=3000.0,
        node_duration=node_duration))
    assert vm.configuration_values[0] == 'orbit'    

@fixture
def matcher_setup():
    models.Mission.delete_all()
    models.Matcher.delete_all()
    m1 = models.Mission({'name': 'M1', 'start': 123})
    m1.save()

    m2 = models.Mission({'name': 'M2', 'start': 4, 'archived': True})
    m2.save()

    matcher1 = models.Matcher({'mission_uuid': m1.uuid, "soi_name": "Kerbin"})
    matcher1.save()

    matcher2 = models.Matcher({'mission_uuid': m1.uuid, "soi_name": "Eeloo"})
    matcher2.save()

    matcher3 = models.Matcher({'mission_uuid': m2.uuid, "soi_name": "Kerbin"})
    matcher3.save()

    matcher4 = models.Matcher({'mission_uuid': m1.uuid, 'vessel_name': 'Launch.*',})
    matcher4.save()

    yield

    m1.delete()
    m2.delete()
    matcher1.delete()
    matcher2.delete()
    matcher3.delete()
    matcher4.delete()

def test_soi_matcher(app_ctx, matcher_setup):
    m1 = models.Mission.find_one(name='M1')
    assert not m1.archived
    m2 = models.Mission.find_one(name='M2')
    assert m2.archived
    
    u = _update("test", "Dres")
    assert not any(
        match_fn(u) for match_fn in models.Matcher.match_functions())

    u = _update("test", "Kerbin")
    matching = [
        match_fn for match_fn in models.Matcher.match_functions()
        if match_fn(u)]
    assert len(matching) == 1
    assert matching[0].mission_uuid == m1.uuid

def test_VesselMatcher(app_ctx, matcher_setup):
    v1 = models.Matcher({'mission_uuid': str(uuid4()), "vessel_name": "Launch.*", 'soi_name': None})
    
    assert any(
        match_fn(_update("Launch Debris", "Duna")) for match_fn
        in models.Matcher.match_functions())
    assert not any(
        match_fn(_update("Station", "Duna")) for match_fn
        in models.Matcher.match_functions())
    assert not any(
        match_fn(_update("Station Debris", "Duna")) for match_fn
        in models.Matcher.match_functions())


@mark.parametrize(
    "irl_time,igt_input,igt_expected",
    [
        (datetime.now().astimezone(), 102.1, 102.1), # datetime object for irl time
        (datetime.now().astimezone(), 'Y1D1 1:05:30.0', 3930.0), # igt as a string
    ]
)
def test_Update_saveload(app_ctx, irl_time, igt_input, igt_expected):
    '''
    time fields survive save/load cycles
    '''
    models.Update.delete_all()
    models.Update({'irl_time': irl_time, 'in_game_time': igt_input}).save()
    update = models.Update.find_one()
    assert irl_time == update.irl_time
    assert igt_expected == update.in_game_time


def test_Update_get_latest(app_ctx):
    '''
    only most recent update is saved
    '''
    for in_game_time in [3.930, 10, 8.1]:
        models.Update({'irl_time': datetime.now(), 'in_game_time': in_game_time}).save()
    
    actual = models.Update.get_latest()
    assert actual.in_game_time == 8.1


def _assert_vessellog(overall_ct, vid, igt, state, mid, vid_ct):
    '''
    repeated assertions in test_Update_put_latest
    '''
    assert overall_ct == models.VesselLog.count(), 'VesselLog row count'
    vl = models.VesselLog.most_recent(vid, igt)
    assert state.id == vl.progress, 'VesselLog progress'
    assert igt == vl.in_game_time, 'VesselLog in game time'
    assert mid == vl.mission_uuid, 'VesselLog mission'
    assert vid_ct == len(list(models.VesselLog.by_vessel(
        vid, vl.in_game_time.time))), 'VesselLog count for one vessel'

def test_Update_put_latest(app_ctx):
    '''
    cover Update.put_latest, which has 2 main side effects:

    1. write Update, which is always replaced
    2. write VesselLog if it meets one of record's criteria

    There's also some small associations to verify: 
    - Vessel links to Mission when Update is matched by a Matcher
    - Matcher must be connected to a valid, unarchived Mission
    - Vessel's 'igt_last_update' gets bumped with Update's time
    '''
    for modeltype in [
            models.Matcher,
            models.Update, 
            models.VesselLog,
            models.Mission]:
        modeltype.delete_all()

    vid1, vid2 = str(uuid4()), str(uuid4())
    # add two rows for two different vessels
    models.Update.put_latest(_update_vals(
        'v1',
        'Kerbin',
        in_game_time=timedelta(seconds=5),
        vessel_id=vid1,
        situation=models.Situation.PRELAUNCH))
    models.Update.put_latest(_update_vals(
        'v2',
        'Kerbin',
        in_game_time=timedelta(seconds=4),
        vessel_id=vid2,
        situation=models.Situation.FLYING))

    # assert each got created
    _assert_vessellog(
        2, vid1, 5.0, models.VesselMachine.prelaunch, None, 1)
    _assert_vessellog(
        2, vid2, 4.0, models.VesselMachine.edl, None, 1)
    
    # first vessel gets a time update, but nothing has changed
    models.Update.put_latest(_update_vals(
        'v1',
        'Kerbin',
        in_game_time=timedelta(seconds=6),
        vessel_id=vid1,
        situation=models.Situation.PRELAUNCH))

    # same assertions, no changes to vessellog
    _assert_vessellog(
        2, vid1, 5.0, models.VesselMachine.prelaunch, None, 1)
    _assert_vessellog(
        2, vid2, 4.0, models.VesselMachine.edl, None, 1)

    # add Missions and Matchers
    mid1, mid2 = str(uuid4()), str(uuid4())
    models.Mission({
        models.Mission.id_field_name(): mid1,
        'name': 'm1',
        'start': 1.0,
    }).save()
    models.Mission({
        models.Mission.id_field_name(): mid2,
        'name': 'm2',
        'start': 2.0,
    }).save()

    models.Matcher({
        'mission_uuid': mid1,
        'vessel_name': 'v1.*',
        'priority': 10,
    }).save()
    models.Matcher({
        'mission_uuid': mid2,
        'soi_name': 'Eeloo',
        'priority': 10,
    }).save()

    # another update for first vessel, which now matches a mission
    models.Update.put_latest(_update_vals(
        'v1',
        'Kerbin',
        in_game_time=timedelta(seconds=7),
        vessel_id=vid1,
        situation=models.Situation.PRELAUNCH))

    # new VL for above association
    _assert_vessellog(
        3, vid1, 7.0, models.VesselMachine.prelaunch, mid1, 2)
    _assert_vessellog(
        3, vid2, 4.0, models.VesselMachine.edl, None, 1)
    
    # time bump for first vessel, no relevant changes
    models.Update.put_latest(_update_vals(
        'v1',
        'Kerbin',
        in_game_time=timedelta(seconds=8),
        vessel_id=vid1,
        situation=models.Situation.PRELAUNCH))
    _assert_vessellog(
        3, vid1, 7.0, models.VesselMachine.prelaunch, mid1, 2)
    _assert_vessellog(
        3, vid2, 4.0, models.VesselMachine.edl, None, 1)
    
    # change situation to create a new row
    models.Update.put_latest(_update_vals(
        'v1',
        'Kerbin',
        in_game_time=timedelta(seconds=9),
        vessel_id=vid1,
        situation=models.Situation.FLYING))
    _assert_vessellog(
        4, vid1, 9.0, models.VesselMachine.launch, mid1, 3)
    _assert_vessellog(
        4, vid2, 4.0, models.VesselMachine.edl, None, 1)

    # revert IGT to a time between updates; should restore last state
    models.Update.put_latest(_update_vals(
        'v1',
        'Kerbin',
        in_game_time=timedelta(seconds=8.5),
        vessel_id=vid1,
        situation=models.Situation.PRELAUNCH))
    # because the t=8.5 update contains no changes to the t=7.0 row,
    # we don't add a new row.
    _assert_vessellog(
        3, vid1, 7.0, models.VesselMachine.prelaunch, mid1, 2)
    _assert_vessellog(
        3, vid2, 4.0, models.VesselMachine.edl, None, 1)

    # archive the associated mission; should trigger new VL
    m1 = models.Mission.get(mid1)
    m1.archived = True
    m1.save()
    models.Update.put_latest(_update_vals(
        'v1',
        'Kerbin',
        in_game_time=timedelta(seconds=10.0),
        vessel_id=vid1,
        situation=models.Situation.FLYING))
    # assert new row
    _assert_vessellog(
        4, vid1, 10.0, models.VesselMachine.launch, None, 3)
    _assert_vessellog(
        4, vid2, 4.0, models.VesselMachine.edl, None, 1)
