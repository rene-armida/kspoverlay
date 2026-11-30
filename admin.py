'''
commands and utilities for cli administration
'''

from datetime import datetime
from inspect import signature
from time import time

from models import *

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
        print('IGT:', KTimestamp(u.in_game_time).as_datetime(), ' | IRL:', u.irl_time.strftime('%c'))
    else:
        print('?')

def time_to_current(ts):
    u = Update.get_latest()
    if u:
        return KTimestamp.as_interval(u.in_game_time - ts)
    return '?'

@help_map.include
def list_missions(**filters):
    '''
    print a list of missions to stdout
    '''
    print_current_time()
    for idx, m in enumerate(Mission.iter_all(order_by=['start'], **filters)):
        print(
            f"{idx+1:2n} {m.name:30} {short_uuid(m.id_field_value())} " +
            f"{KTimestamp.as_datetime(m.start):>16} +{time_to_current(m.start)}"
        )

@help_map.include
def list_vessel_logs(**filters):
    '''
    print a list of vessel logs to stdout
    '''
    print_current_time()
    for idx, i in enumerate(VesselLog.iter_all(order_by=['-in_game_time'], **filters)):
        print(
            f"{idx+1:2n} VSL:{short_uuid(i.vessel_id):14} MIS:{short_uuid(i.mission_uuid):14}" +
            f"{KTimestamp.as_datetime(i.in_game_time):>16} +{time_to_current(i.in_game_time)}" + 
            f"{i.progress:>10}"
        )

@help_map.include
def create_tables():
    for modeltype in [
            Matcher,
            Update, 
            VesselLog,
            Mission]:
        modeltype.create_table()
