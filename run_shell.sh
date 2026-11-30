#!/bin/bash
set -e

CONF="$1"
if [ -z "$CONF" ]; then
	>&2 echo "ERROR - usage: $0 path-to-conf.toml"
	exit 1
fi

KSPOVERLAY_CONF="$CONF" flask --app kspoverlay shell
