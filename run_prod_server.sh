#!/bin/bash

LOCAL_IP="$(ipconfig getifaddr en0)"
BIND="$LOCAL_IP:8001"

gunicorn -w 4 -b "$BIND" -c gunicorn_hooks.py kspoverlay:app
