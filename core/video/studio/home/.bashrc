PS1='\[\e[1;32m\]\u@\h\[\e[0m\]:\[\e[1;34m\]\w\[\e[0m\]\$ '
alias ls='ls --color=auto'
export LESS=-R LANG=C.UTF-8
# Output that does not end with a new line would push the prompt to the right; this moves the prompt to its own line
PROMPT_COMMAND='printf "%*s\r" $((COLUMNS-1)) ""'
