#!/bin/sh
set -eu

export IRCAD11_BE_CORRECTION_STEP=0.0000025
export IRCAD11_IDA_CELL_CORRECTIONS=1
export IRCAD11_IDA_RETRY_DIAGNOSTICS=1
export IRCAD11_STEADY_CHECKPOINT="$PWD/checkpoints"

case "$1" in
  initialize)
    export IRCAD11_BACKWARD_EULER_FROM_NATIVE_STATE=1
    export IRCAD11_FULL_ERROR_CONTROL_TIME=0.005
    export IRCAD11_INITIAL_STATE_OUTPUT="$PWD/initial-state"
    export IRCAD11_STARTUP_DIFFERENTIAL_TOLERANCE_FACTOR=4
    export IRCAD11_STARTUP_JACOBIAN_SETUP_DELTA=0.05
    export IRCAD11_EXIT_AFTER_INITIAL_STATE=1
    ;;
  run)
    export IRCAD11_FULL_ERROR_CONTROL_TIME=5.59
    read -r checkpoint <"$3"
    test "$checkpoint" = initial-state/attempt-1
    IRCAD11_INITIAL_STATE_INPUT="$(dirname "$3")/$checkpoint"
    export IRCAD11_INITIAL_STATE_INPUT
    export IRCAD11_INITIAL_STATE_PARAMETERS="$IRCAD11_INITIAL_STATE_INPUT/parameters.prm"
    ;;
  *) exit 2 ;;
esac
exec /opt/ircad11-runtime/bin/ircad11_native_startup_cached "$2"
