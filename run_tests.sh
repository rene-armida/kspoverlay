#!/bin/bash

# for coverage: 
# --cov=kspoverlay --cov-report=term-missing
python -m pytest "$@"
