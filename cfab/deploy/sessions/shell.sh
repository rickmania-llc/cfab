# Read by interactive shells: it lets the agents run in sessions that outlive their terminal.
# In a function, both shells still know the file it was defined in, so nothing else has to be remembered.
case $- in
*i*)
    if ! typeset -f claude >/dev/null 2>&1; then
        function claude {
            if [ -t 0 ] && [ -t 1 ] && [ "${CFAB_SESSIONS:-}" != off ] &&
                [ ! -e "${XDG_CONFIG_HOME:-$HOME/.config}/cfab/sessions.off" ]; then
                local folder="${BASH_SOURCE:-}" python=""
                [ -n "${ZSH_VERSION:-}" ] && eval 'folder=${(%):-%x}'
                folder="${folder%/*}"
                [ -r "$folder/interpreter" ] && read -r python <"$folder/interpreter"
                if [ -x "$python" ] && [ -r "$folder/run.py" ]; then
                    "$python" -I -S "$folder/run.py" start claude "$@"
                    return
                fi
            fi
            command claude "$@"
        }
    fi
    if ! typeset -f agy >/dev/null 2>&1; then
        function agy {
            if [ -t 0 ] && [ -t 1 ] && [ "${CFAB_SESSIONS:-}" != off ] &&
                [ ! -e "${XDG_CONFIG_HOME:-$HOME/.config}/cfab/sessions.off" ]; then
                local folder="${BASH_SOURCE:-}" python=""
                [ -n "${ZSH_VERSION:-}" ] && eval 'folder=${(%):-%x}'
                folder="${folder%/*}"
                [ -r "$folder/interpreter" ] && read -r python <"$folder/interpreter"
                if [ -x "$python" ] && [ -r "$folder/run.py" ]; then
                    "$python" -I -S "$folder/run.py" start agy "$@"
                    return
                fi
            fi
            command agy "$@"
        }
    fi
    ;;
esac
