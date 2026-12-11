# Security policy

## Reporting a vulnerability

Please report security problems privately through GitHub's
[private vulnerability reporting](https://github.com/FaroCast/farocast/security/advisories/new), not in a public
issue. Include what you found, how to reproduce it and the version (`farocast version`). We aim to reply within
seven days.

## Scope

In scope: the Farocast API and UI, the setup wizard, how keys are stored and read, the browser worker, and anything
that could let another program or website act through Farocast.

Not a vulnerability on its own:

- Something that needs an attacker who already has your user account on the same computer.
- A platform restricting an account that used the experimental browser mode. That risk is documented.
- Missing hardening headers on the local UI, which listens on 127.0.0.1 only.

## Supported versions

Only the latest release gets security fixes while Farocast is in 0.x.
