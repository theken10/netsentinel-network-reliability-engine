# Security policy

NetSentinel is a local learning and portfolio project, not a production network-management service.

- Run fault scripts only after creating the isolated namespaces with setup_lab.sh.
- The collector reads Linux interface state and counters; it does not change interface configuration.
- The REST API is intended to bind to 127.0.0.1 during development.
- The Unix socket is created with owner-only permissions. Run the collector with sufficient privileges to connect.
- Do not expose the API or socket to untrusted networks.
- Do not add arbitrary shell-command execution to the API.
- Never commit credentials, private network details, or sandbox tokens.
- Report security issues privately to the repository owner before public disclosure.
