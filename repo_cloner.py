#!/usr/bin/env python3
"""Run repo-cloner from a source checkout without installing it: python repo_cloner.py

The code is in the repo_cloner package next to this file; an installed copy has the
repo-cloner command and python -m repo_cloner instead.
"""
import sys

from repo_cloner.core import main

if __name__ == "__main__":
    sys.exit(main())
