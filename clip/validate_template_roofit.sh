#!/bin/bash

## this is the validation script for @@ANALYSES@@ @@TOPO@@
## the template inifile was @@ORIGINIFILE@@

export CODEDIR=@@CODEDIR@@

SCRIPT=$(readlink -f $0)

# ml load texlive/20210324-gcccore-10.2.0
# ml load texlive/20220321-gcc-12.2.0

## `conda activate` needs conda's shell hook. Interactive shells get it from
## `conda init` in ~/.bashrc, but SLURM batch shells are non-interactive and
## don't source ~/.bashrc, so set it up explicitly here.
if ! declare -F conda >/dev/null 2>&1; then
    _conda_sh=""
    if command -v conda >/dev/null 2>&1; then
        _conda_base="$(conda info --base 2>/dev/null)"
        if [ -n "$_conda_base" ] && [ -f "$_conda_base/etc/profile.d/conda.sh" ]; then
            _conda_sh="$_conda_base/etc/profile.d/conda.sh"
        fi
    fi
    if [ -z "$_conda_sh" ]; then
        for _conda_base in \
            "${CONDA_BASE:-}" "${CONDA_ROOT:-}" "${MAMBA_ROOT_PREFIX:-}" \
            "$HOME/miniconda3" "$HOME/anaconda3" "$HOME/miniforge3" "$HOME/mambaforge" \
            /opt/conda /usr/local/miniconda3 \
            /software/system/miniforge3/* ; do
            if [ -n "$_conda_base" ] && [ -f "$_conda_base/etc/profile.d/conda.sh" ]; then
                _conda_sh="$_conda_base/etc/profile.d/conda.sh"
                break
            fi
        done
    fi
    if [ -n "$_conda_sh" ]; then
        . "$_conda_sh"
    fi
fi
conda activate spey-roofit-lock
export PYTHONPATH=$HOME/git/smodels:$HOME/git/smodels-utils/:$HOME/git/protomodels/
export PATH=~/.conda/envs/spey-roofit-lock/bin/:/scratch-cbe/users/wolfgan.waltenberger/miniconda3/envs/spey-roofit-lock/bin/python:$PATH

cd @@CODEDIR@@/smodels-utils/validation
@@PYTHON_EXE@@ ./runValidation.py -p @@INIFILE@@ @@KEEP@@
# ~/.conda/envs/spey-roofit-lock/bin/python ./runValidation.py -p @@INIFILE@@ @@KEEP@@
# sleep 5
# rm @@INIFILE@@
# rm $SCRIPT
