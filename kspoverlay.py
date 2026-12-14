from datetime import datetime
from enum import StrEnum
import json
import os
from tempfile import mktemp
from traceback import print_exc
from uuid import uuid4

from flask import Flask, flash, g, render_template, redirect, request, Response
from loguru import logger
import tomllib
import werkzeug.exceptions

from admin import admin_help, help_map
from models import *

app = Flask(__name__)

@app.shell_context_processor
def admin_shell():
    admin_help()
    return help_map.funcs | {
        'close_db': close_db,
        'Display': Display,
        'KTimestamp': KTimestamp,
        'get_db': get_db,
        'Matcher': Matcher,
        'Mission': Mission,
        'Situation': Situation,
        'Update': Update,
        'VesselLog': VesselLog,
        'VesselMachine': VesselMachine
    }

def _apply_conf(flask_app):
    '''
    load config from file, provide defaults where necessary

    require an environment var in order to differentiate from runs under test;
    otherwise db caching causes db url confusion and we end up modifying the 
    persistent db unintentionally.

    TODO this isn't perfect: the app assumes it's running under test
    unless redirected by environment variable. Better to have the test infra
    divert away, and let missing config errors propagate.
    '''
    # load config, let exceptions propagate
    # this doesn't work:
    # app.config.from_file("config.toml", load=tomllib.load, text=False)

    conf_path = os.environ.get('KSPOVERLAY_CONF')
    if not conf_path:
        conf = {
            'db_file': ':memory:',
            'app_log_level': 'WARNING',
            'request_log': ':temp:',
            'app_log': ':temp:',
            'SECRET_KEY': str(uuid4()),
        }
    else:
        with open(conf_path, 'rb') as config_fp:
            conf = tomllib.load(config_fp)
    flask_app.config.update(conf)
_apply_conf(app)

# log functions
def _log_functor(config_key):
    def get_log():
        '''
        return path to requested log file
        '''
        if app.config[config_key] == ':temp:':
            # TODO cleanup these log files on shutdown
            app.config[config_key] = mktemp(prefix=config_key, suffix='.log')
        return app.config[config_key]
    return get_log

get_request_log = _log_functor('request_log')
get_app_log = _log_functor('app_log')

# custom application logging
def format_log(record):
    '''
    return format string for loguru record object
    '''
    fmt = "{time} | {level} | {module}:{function}:{line} - {message}"
    extra = record.get('extra', {})
    if extra:
        fmt += ' | {extra}'

    fmt += "\n{exception}"
    return fmt

# TODO: add log rotation to request log; maybe zip up older logs
logger.add(get_app_log(), format=format_log, level=app.config['app_log_level'])

# avoid db concurrency errors
# see https://www.iditect.com/faq/python/using-sqlalchemy-session-from-flask-raises-quotsqlite-objects-created-in-a-thread-can-only-be-used-in-that-same-threadquot.html


@app.before_request
def before_request():
    get_db()
    g.session = g.sessionmaker()

@app.after_request
def after_request(response):
    close_db()
    return response

# template filters

@app.template_filter()
def ktime(tval):
    return KTimestamp(tval).as_datetime()

@app.template_filter()
def kinterval(tval):
    return KTimestamp(tval).as_interval()

# routes

@app.route("/")
def index():
    return redirect(f'/admin/mission')

@app.route("/admin/mission")
def admin_mission_list():
    return render_template('admin_mission.html', missions=Mission.by_start())

@app.route("/admin/mission/_new", methods=["GET", "POST"])
def admin_mission_new():
    if request.method == 'POST':
        vals = request.form.copy()
        vals['start'] = KTimestamp.parse(vals['start'])
        errors = False
        if not vals['name']:
            flash('Invalid name', 'error')
            errors = True
        if not vals['start']:
            flash('Invalid start date, use YxxDxx H:MM:SS')
            errors = True

        if not errors:
            try:
                mission = Mission(vals)
                mission.save()
                flash('success', 'info')
                return redirect(f'/admin/mission')
            except ValidationError as exc:
                flash(exc.message, 'error')
    return render_template('admin_mission_editor.html')

@app.route("/admin/mission/<mission_uuid>")
def admin_mission_edit():
    mission = Mission.find_one(uuid=mission_uuid)
    if not mission:
        return ('', 404)
    return render_template('mission_edit.html', mission=mission)

@app.route("/overlay/standby")
def standby():
    return render_template('standby.html')

@app.route("/overlay/flight")
def flight():
    args = {}
    # args = {
    #     'ut': 14322,
    #     'clock': 'run',
    #     'missions': {
    #         'name': "Lond III",
    #         'priority': 10,
    #         'last_update': 12355,
    #         'start': 2031,
    #     }
    # }
    if 'scale' in request.args:
        args['scale'] = request.args['scale']
    return render_template('flight.html', **args)

@app.route("/matcher")
def matcher_list():
    return [matcher.as_json_dict() for matcher in Matcher.iter_all()]

@app.route("/matcher", methods=["POST"])
def matcher_post():
    matcher = Matcher(request.json)
    matcher.save()
    return redirect(f'/matcher/{matcher.uuid}')

@app.route("/matcher/<idval>", methods=["PATCH"])
def matcher_patch(idval):
    return _generic_patch(Matcher, idval)

@app.route("/matcher/<matcher_uuid>", methods=["GET"])
def matcher_get(matcher_uuid):
    matcher = Matcher.find_one(uuid=matcher_uuid)
    if not matcher:
        return ('', 404)
    return matcher.as_json_dict()

@app.route("/matcher/<matcher_uuid>", methods=["DELETE"])
def matcher_delete(matcher_uuid):
    matcher = Matcher.find_one(uuid=matcher_uuid)
    matcher.delete()
    return ('', 200)

@app.route("/vessellog/<vessel_id>", methods=["GET"])
def vessel_log_get(vessel_id):
    return [
        log.as_json_dict()
        for log in VesselLog.by_vessel(vessel_id)
    ]

@app.route("/mission")
def mission_list():
    return [mission.as_json_dict() for mission in Mission.iter_all()]

@app.route("/mission", methods=["POST"])
def mission_post():
    Mission(request.json).save()
    m = Mission.find_one(name=request.json['name'])
    return redirect(f'/mission/{m.uuid}')

@app.route("/mission/<mission_uuid>", methods=["GET"])
def mission_get(mission_uuid):
    try:
        m = Mission.get(mission_uuid)
    except ValueError:
        return ('', 404)
    return m.as_json_dict()

def _generic_patch(model_type, idval):
    try:
        obj = model_type.get(idval)
    except ValueError:
        return ('', 404)
    # do not allow changing id
    if model_type.id_field_name() in request.json:
        return ('disallowed field: ' + model_type.id_field_name(), 400)
    for k, v in request.json.items():
        setattr(obj, k, v)
    obj.save()
    return ('', 200)

@app.route("/mission/<mission_uuid>", methods=["PATCH"])
def mission_put(mission_uuid):
    try:
        m = Mission.get(mission_uuid)
    except ValueError:
        return ('', 404)
    # do not allow changing id
    if m.id_field_name() in request.json:
        return ('disallowed field: ' + m.id_field_name(), 400)
    for k, v in request.json.items():
        setattr(m, k, v)
    m.save()
    return ('', 200)

@app.route("/mission/<mission_uuid>", methods=["DELETE"])
def mission_delete(mission_uuid):
    m1 = Mission.find_one(uuid=mission_uuid)
    m1.delete()
    return ('', 200)

@app.route("/update", methods=["POST"])
def update_post():
    '''
    plugin is sending us latest game data
    '''
    # log all requests, capture error output if an exception occurs
    with open(get_request_log(), 'a') as log_fp:
        # start of line
        log_fp.write('[' + datetime.now().strftime('%c') + '] ')
    with open(get_request_log(), 'ab') as log_fp:
        # request content is binary, dump as-is
        log_fp.write(request.get_data())
    with open(get_request_log(), 'a') as log_fp:
        log_fp.write('\n')
        try:
            request_json = request.get_json()
        except werkzeug.exceptions.BadRequest as exc:
            logger.error('Client sent invalid content, ignoring')
            return ('Invalid JSON content', 415)

        # status code indicates if we matched
        try:
            return ('', 200 if Update.put_latest(request_json) else 202)
        except Exception as exc:
            print_exc(file=log_fp)

            msg = f'Invalid update data. {exc}'
            if exc.__cause__:
                msg += f". {exc.__cause__}"
            return (msg, 400)

def _get_latest_data():
    '''
    return (display, Update, VesselLog, Mission)
    gathers all latest associated info and infers display mode
    '''
    update = Update.get_latest()
    if not update:
        return Display.STANDBY, None, None, None

    try:
        vessel = update.get_VesselLog()
    except ValueError:
        return Display.STANDBY, update, None, None

    if vessel:
        try:
            mission = vessel.get_Mission()
        except ValueError:
            mission = None

    if vessel.progress == VesselMachine.prelaunch.id:
        display = Display.PRELAUNCH
    elif vessel.progress == VesselMachine.orbit.id:
        # TODO: rename VesselMachine's state to "flight" to match
        display = Display.FLIGHT
    elif vessel.progress == VesselMachine.launch.id:
        display = Display.LAUNCH
    elif vessel.progress == VesselMachine.edl.id:
        display = Display.EDL
    elif vessel.progress == VesselMachine.burn.id:
        display = Display.BURN
    else:
        display = Display.STANDBY

    return display, update, vessel, mission

@app.route("/_display")
def get_display_latest():
    display, update, vessel, mission = _get_latest_data()
    return Response(display, content_type="text/plain")

@app.route("/update/_latest")
def get_update_latest():
    '''
    Vue app in OBS overlay is asking for latest info
    '''
    display, update, vessel, mission = _get_latest_data()

    if not update:
        return ('no update data', 404)
    
    return update.as_json_dict() | {
        # add in stuff frontend needs
        "display": display,
        "mission_name": mission.name if mission else None,
        'mission_elapsed_time': (update.in_game_time - mission.start).as_interval() if mission else None,
        "steps": mission.steps,
        "cur_step": mission.cur_step,
    }
