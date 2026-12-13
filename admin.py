'''
commands and utilities for cli administration
'''

from datetime import datetime
from inspect import signature
from time import time

from loguru import logger

from models import *

LIMIT = 50
CACHE_TIME = 1.0
def time_cache(fn):
    '''
    cache result for CACHE_TIME
    '''

    def wrapped(*args, **kwargs):
        if hasattr(fn, 'retval') and hasattr(fn, 'tm') and time() - fn.tm < CACHE_TIME:
            return fn.retval
        fn.retval = fn(*args, **kwargs)
        fn.tm = time()
        return fn.retval
    return wrapped

class HelpMap:
    def __init__(self):
        self.sigs = {}
        self.funcs = {}

    def include(self, fn):
        self.sigs[fn.__name__] = signature(fn)
        self.funcs[fn.__name__] = fn
        return fn

    def __iter__(self):
        return ((k, self.sigs[k]) for k in sorted(self.sigs.keys()))

help_map = HelpMap()

@help_map.include
def admin_help():
    print('Admin functions; run admin_help() to repeat')
    for name, sig in help_map:
        print(f'{name:<30} {sig}')

@time_cache
@help_map.include
def print_current_time():
    u = Update.get_latest()
    if u:
        print('IGT:', KTimestamp(u.in_game_time).as_datetime(), ' | IRL: ', u.irl_time.strftime('%c'))
    else:
        print('?')

def elapsed(ts):
    u = Update.get_latest()
    if u:
        return KTimestamp.as_interval(u.in_game_time - ts)
    return '?'

def enum_results(modeltype, order_by, filters, limit=LIMIT):
    '''
    gen pairs (idx, model)
    '''
    return enumerate(modeltype.iter_all(
        order_by=order_by, _limit=limit, **filters))

@help_map.include
def list_missions(**filters):
    '''
    print a list of missions to stdout
    '''
    print_current_time()
    for idx, m in enum_results(Mission, ['start'], filters):
        _print_mission(idx, m)


def _print_mission(idx, mission):
    mstat = 'AR' if mission.archived else 'OK'
    print(
        f"{idx+1:2n} {mission.name:30} "
        f"{short_uuid(mission.id_field_value())} "
        f"{KTimestamp.as_datetime(mission.start):>16} "
        f"+{elapsed(mission.start)} {mstat}"
    )
    print(
        f"   {mission.prev_step_text:<15} >>"
        f" {mission.cur_step_text:<15} >>"
        f" {mission.next_step_text:<15}"
    )

def _print_vessel_log(idx, vessel_log):
    m = None
    if vessel_log.mission_uuid:
        m = Mission.get(vessel_log.mission_uuid, _none_if_missing=True)
    print(
        f"{idx+1:2n} VSL:{short_uuid(vessel_log.vessel_id):14} "
        f"{vessel_log.vessel_name:<20} "
        f"{vessel_log.progress:<10}"
    )
    if m:
        print(
            f"   MIS:{short_uuid(vessel_log.mission_uuid):14} " +
            f"{m.name:<20} "
            f"{KTimestamp.as_datetime(vessel_log.in_game_time):<16} "
            f"+{elapsed(m.start)}"
        )
    else:
        print(
            f"   MIS:?              " +
            f"                     "
            f"{KTimestamp.as_datetime(vessel_log.in_game_time):<16} "
        )

@help_map.include
def list_vessel_logs(**filters):
    '''
    print a list of vessel logs to stdout
    '''
    print_current_time()
    for idx, i in enum_results(VesselLog, ['-in_game_time'], filters):
        _print_vessel_log(idx, i)

def short_regex(expr):
    if not expr:
        return '.*'

    if len(expr) > 18:
        expr = expr[:18]
    return f"^{expr}$"

@help_map.include
def list_matchers(**filters):
    '''
    print a list of vessel matchers
    '''
    for idx, i in enum_results(Matcher, ['vessel_name', 'soi_name'], filters):
        try:
            mission = Mission.get(i.mission_uuid)
            mstat = 'AR' if mission.archived else 'OK'
        except ValueError:
            mstat = 'XX'

        print(
            f"{idx+1:2n} {short_uuid(i.id_field_value())} "
            f"{i.priority:2n} "
            f"{short_regex(i.vessel_name):<20} "
            f"{short_regex(i.soi_name):<20} "
            f"MIS:{short_uuid(i.mission_uuid)} {mstat} "
        )

@help_map.include
def clear_vessel_mission(vessel_id):
    '''
    remove most recent mission assignment for vehicle
    '''
    u = Update.get_latest()
    if not u:
        print("no Updates; run flight scene to collect data")
        return
    try:
        vessel_id = VesselLog.short_to_long(vessel_id)
    except ValueError:
        pass
    vl = VesselLog.most_recent(vessel_id, u.in_game_time)
    if not vl:
        print(f'no VesselLogs for {vessel_id}')
        return
    print("found most recent VesselLog")
    _print_vessel_log(1, vl)

    vl.mission_uuid = None
    VesselLog.insert(
        vl.vessel_id,
        vl.in_game_time + .01, # just enough to win sorting
        vl.progress,
        vl.vessel_name
    )

@help_map.include
def assign_vessel_mission(vessel_id, mission_uuid):
    '''
    duplicate the most recent VesselLog with the provided mission
    '''
    u = Update.get_latest()
    if not u:
        print("no Updates; run flight scene to collect data")
        return

    try:
        vessel_id = VesselLog.short_to_long(vessel_id)
    except ValueError:
        pass
    vl = VesselLog.most_recent(vessel_id, u.in_game_time)
    if not vl:
        print(f'no VesselLogs for {vessel_id}')
        return

    try:
        mission_uuid = Mission.short_to_long(mission_uuid)
    except ValueError:
        pass
    try:
        m = Mission.get(mission_uuid)
    except ValueError:
        print(f"No Mission matching {mission_uuid}")
        return

    new_vl = VesselLog.insert(
        vl.vessel_id,
        vl.in_game_time,
        vl.progress,
        mission_uuid=mission_uuid)

@help_map.include
def assign_mission_step(mission_uuid, step, _safe=True):
    '''
    assign cur_step to a mission
    supports relative increments (+1, -1) and absolute (4)
    assumes this applies to the mission of the most recent vessel
    '''
    u = Update.get_latest()
    if not u:
        print("no Update data, run the flight mode")
        return
    vl = VesselLog.most_recent(u.vessel_id, u.in_game_time)
    if not vl:
        print("no matching VesselLog data")
        return
    if not vl.mission_uuid:
        print("VesselLog isn't matched to a Mission; see Matchers")
        return
    try:
        m = Mission.get(vl.mission_uuid)
    except ValueError:
        print(f"could not find mission with id {vl.mission_uuid}")
        return

    if m.archived:
        print(f"Mission with id {vl.mission_uuid} is archived")
        return

    orig_step = m.cur_step
    if isinstance(step, str):
        # requesting relative adjustment?
        if step.startswith('+'):
            step = orig_step + int(step[1:])
        elif step.startswith('-'):
            step = orig_step - int(step[1:])
        else:
            print(f"unexpected input: {step}")
            return
    else:
        try:
            step = int(step)
        except:
            print(f"not a valid step value: {step}")
            return

    print("found VesselLog")
    _print_vessel_log(1, vl)

    if _safe:
        now = datetime.now().astimezone()
        diff = (now - u.irl_time).seconds
        if diff > 10.0:
            print(f"most recent Update is {diff}s old; that looks suspicious")
            return

    logger.warning(
        f"admin updating mission {m.id_field_value()} step {orig_step} -> {step}")
    m.cur_step = step
    m.save()
    print("success")
    _print_mission(1, m)

@help_map.include
def assign_vessel_progress(progress):
    # validate arg, allow exceptions to propagate
    VesselMachine().current_state_value = progress
    
    u = Update.get_latest()
    vl = u.get_VesselLog()
    VesselLog.insert(
        vl.vessel_id,
        vl.in_game_time + 0.01,
        progress,
        vl.vessel_name,
        vl.mission_uuid)

@help_map.include
def create_tables():
    for modeltype in [
            Matcher,
            Update, 
            VesselLog,
            Mission]:
        modeltype.create_table()
