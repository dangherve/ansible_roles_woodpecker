# Woodpecker agent configuration

Agent hosts must explicitly define woodpecker_agents (an empty list is permitted). Use the explicit name/servers and backends/profile format; the role reads woodpecker_agents directly. Complete commented inventory examples are in defaults/main.yml.

Agent-only hosts also need a minimal `woodpecker_servers` registry for the servers they reference. Keep server OAuth and database credentials on the server hosts, not in shared agent inventory. For example, using shared registration:

    ciAgent: true
    woodpecker_servers:
      - name: ci
        domainName: example.org
        rpcPort: 9000
        agentSecret: "{{ vault_ci_agent_secret }}"
      - name: ci2
        domainName: example.org
        rpcPort: 9001
        agentSecret: "{{ vault_ci2_agent_secret }}"

Select the corresponding agents on that host:

    woodpecker_agents:
      - name: ci
        backends: [docker, local]
      - name: ci2
        backends:
          - name: docker
            max_workflows: 5
          - name: local
            state: stopped

You can use servers: [ci, ci2] instead of name. Select a profile with profile: standard. Define profiles as mappings with backends and optional common settings. Full customization without profiles remains supported.

    woodpecker_agent_profiles:
      standard:
        backends:
          - name: docker
            max_workflows: 2
          - local

    woodpecker_agents:
      - servers: [ci, ci2]
        profile: standard
        backends:
          - name: docker
            max_workflows: 4

Backend entries merge by (name, optional instance); enabled: false omits a profile backend. An omitted backend is not removed from an existing machine automatically. Explicit state: absent removes a declared role-managed unit. Use explicit names per backend for single-server custom identities. Precedence: global defaults, server settings, backend defaults, profile settings, profile backend, individual entry, individual backend. Health ports are deterministic by clientName; explicit ports can override them; collisions fail before deployment.

## Systemd and files

Units are generated only in /etc/systemd/system. No automatic move/removal of old /lib/systemd/system units is performed. Stop/disable and remove obsolete units yourself before deploying. Registration files and credentials now use:

    /etc/woodpecker/agents/ci_docker/agent.env
    /etc/woodpecker/agents/ci_docker/agent.secret
    /etc/woodpecker/agents/ci_docker/registration/agent.conf

The extra registration directory allows an unprivileged agent to write its own registration while the parent configuration remains root-owned. The role does not copy old flat registration files; if retaining an identity, move the old file to the new registration directory while the old service is stopped, using the new service user/group and restrictive permissions. Do not copy an identity to more than one agent.

    woodpecker_agent_work_dir: /var/lib/woodpecker

Working directories are automatically derived from the root plus clientName; local workspaces use a workspaces subdirectory. Docker workflows still use Docker-managed workspaces.

By default each managed agent gets its own deterministic wp-<hash> system user and group. Docker agents get the docker supplementary group through systemd (Docker socket access remains privileged). Override user, group, supplementary_groups and manage_account in defaults/profile/backend if needed. Explicit custom account sharing weakens isolation. By default the shared configuration root is root-owned 0711 and server Compose and environment files are root-only. An optional `woodpecker_admin_group` (an existing trusted Unix group) enables group read/list access to the generated agent environments and server configuration, including server credentials. Agent credentials retain their dedicated service group; registration and workspaces remain private. Never put service accounts in the administrator group. With this option, agent configuration directories allow traversal of known paths (0751), with individual file permissions controlling access. New units restart always except explicit systemctl stop, with 10s delay and 60s stop timeout. Override systemd settings per agent.

    state: present  # present, stopped, absent, unmanaged

Stopped agents are disabled at boot. Absent removes a unit only if it carries this role's marker, and removes the generated env/secret. By default the local registration, remote record, workspace and account remain. Optional API removal is described below. Unmanaged agents have no per-agent tasks; a shared package upgrade can still affect their binary. No pruning or automatic draining yet.

## Labels and volumes

A default hostname label is inventory_hostname, so existing host-targeted workflows can use hostname: fr while each registered agent has a distinct identity. Explicit hostname labels override the default. Local agents require !backend=local. Existing volume is passed through as WOODPECKER_VOLUME, whose upstream meaning is unverified; the new docker_volumes list/string emits WOODPECKER_BACKEND_DOCKER_VOLUMES for workflow step containers.

    backends:
      - name: docker
        docker_volumes:
          - /etc/timezone:/etc/timezone:ro

## Agent tokens

Shared mode uses the central server agentSecret. Manual individual mode accepts a token created on the server:

    backends:
      - name: docker
        registration: individual
        agent_token: "{{ vault_ci_docker_token }}"

Both use a separate protected secret file. An agent token is not an administrator API token; administrative tokens must remain on the controller. Changing registration method does not delete old remote registrations or automatically migrate identities.

### Automatically generate a shared secret

Install/configure `dangherve.shared_state` (v1.2.1 or compatible) on each controller, using the same shared-state inventory ID, primary and encryption key. The role does not deploy shared-state infrastructure. Use encrypted storage for credentials.

For a new server, omit `agentSecret` from the server and its agent-only registry entries. The first deployment (server or agent) creates a 64-character random secret in namespace `woodpecker`, key `servers/<server-fqdn>/agentSecret` (lowercase, without a trailing dot). Every subsequent deployment reuses it, including deployments using a different controller. An explicit secret bypasses this feature.

**Existing server:** Before removing an existing explicit secret, import that same working value once using a controller task (example for ci.example.org):

    - name: Import existing shared agent secret
      dangherve.shared_state.record:
        namespace: woodpecker
        key: servers/ci.example.org/agentSecret
        action: put
        expected_revision: 0
        value: "{{ vault_ci_agent_secret }}"
        sensitive: true
      no_log: true

If the key already exists, compare/reconcile it instead of overwriting it. Only omit the explicit value after the store contains the working secret, and omit it consistently on all server and agent hosts. No automatic rotation or migration is performed. A missing/unavailable secret fails deployment; a first creation in check mode cannot supply a value.

### Automatically register an individual agent

For a new agent, use the following inventory. The administrator API token is controller-only; it is distinct from the automatically generated agent token. Set `public_url` if using a reverse proxy with a custom external URL.

    woodpecker_servers:
      - name: ci
        domainName: example.org
        rpcPort: 9000
        api_token: "{{ vault_ci_api_token }}"

    woodpecker_agents:
      - name: ci
        backends:
          - name: docker
            registration: individual

When `agent_token` is omitted, the role creates a server-wide agent through the HTTPS API and stores its ID and token in encrypted shared state, namespace `woodpecker`, key `servers/<server-fqdn>/agents/<inventory_hostname>/<clientName>`. It reuses the token across playbook runs and controllers, verifying the remote ID, name and token. Manual `agent_token` always takes precedence and requires neither API registration nor shared state.

Start with a new identity: do not use automatic enrollment to adopt an existing manually registered agent. An existing local registration file blocks enrollment. If the API confirms a saved registration is absent and the local file is absent, the role can create a replacement. An explicitly absent agent with an API token can use the removal procedure below; the old shared-state record is retained until a subsequent enrollment. Do not run simultaneous deployment and removal for the same agent.

**Interrupted enrollment:** The role first commits a `pending` reservation using a shared-state revision check, then calls the creation API once and saves the returned ID and token. It never blindly retries a POST. If interrupted after the reservation, the next run fails rather than creating a duplicate. Inspect the server and shared-state record. With the current revision, use `dangherve.shared_state.record` with `action: put`, `expected_revision`, `sensitive: true`, and a JSON string value of either `{"state":"registered","name":"<agent-hostname>","id":123,"token":"<existing-agent-token>"}` when the matching remote record is confirmed, or `{"state":"removed","name":"<agent-hostname>"}` only after confirming no remote record was created. Never expose tokens in logs or commit them to Git. First enrollment cannot run in check mode. If storage has a queued change or conflict, reconcile it using the shared-state collection before continuing.

## Optional removal of the server registration

Supply a Woodpecker administrator personal access token in the relevant server registry entry (including on agent-only inventory if used for removal). Keep it in Ansible Vault:

    woodpecker_servers:
      - name: ci
        domainName: example.org
        port: 8443
        rpcPort: 9000
        agentSecret: "{{ vault_ci_agent_secret }}"
        api_token: "{{ vault_ci_api_token }}"

    woodpecker_agents:
      - name: ci
        backends:
          - name: docker
            state: absent

The role stops the managed unit and uses its existing registration ID and recorded
agent name to verify the remote agent, then deletes it using the Woodpecker API.
Requests run on the Ansible controller over HTTPS with certificate verification,
using `public_url` if supplied or the server's name/domain and HTTPS port (443 by
default). The token is not written to the agent configuration. On successful
deletion or if the record is already absent, the local registration is also
removed. On API or identity errors the role fails before removing the local
configuration and registration, so the removal can be retried. The agent remains
stopped. If the unit or registration file is already missing, remote removal is
skipped; clean up any remaining server record manually. Without a token, removal
remains local-only. Workspaces and system accounts are never deleted by this action.
Only explicitly absent agents are removed; no automatic pruning or draining.

## Test

Run from the role root:

    ANSIBLE_FILTER_PLUGINS=./filter_plugins ansible-playbook -i localhost, -c local tests/prepare_agents.yml

No production services are touched by this test. Test actual packages, account access, directories and services on a nonproduction host before deploying.

### Existing accounts and flat configuration

The role creates a configured user only if it does not already exist; it does not change an existing account's shell/home/group. The root configuration directory must be owned by root. The role protects its current configuration paths only. Keep all unrelated or previous sensitive files outside the traversable configuration root, or restrict them to root before deployment.


## Multiple instances of one backend

A backend can have an optional instance suffix. Omit it for the normal agent.
Local service names and paths always use server_backend or server_backend_instance,
independent of the number of configured agents. The former woodpecker_agent_naming variable is removed.
The default backend is Docker if neither an entry nor its profile supplies backends.
An explicitly empty backend list without profile backends is rejected.
The global max_workflows default is 1 for every backend; override it when needed.

    woodpecker_agents:
      - name: ci
        backends:
          - docker
          - local
          - name: local
            instance: deploy
            labels:
              purpose: deploy
            max_workflows: 1

This creates ci_docker, ci_local and ci_local_deploy. Adding the named instance
does not change the other agent names, directories or default identities.
Profiles and overrides merge by backend name and instance. Duplicate keys within
one list are rejected. Structured labels merge by key, with later values winning;
the existing label string remains supported.
An unnamed and a named instance of the same backend can coexist. To remove an
instance declare the same backend and instance with state: absent.
No automatic pruning or local service renaming occurs. Existing legacy local units named ci
instead of ci_local must be deactivated manually (or using the separate cleanup
role) before redeployment. Explicit clientName remains available. The registered Woodpecker agent name defaults to inventory_hostname_backend or inventory_hostname_backend_instance (for example fixe_docker or fixe_local_deploy). Each server has its own agent namespace. Override it with agent_hostname when needed. Existing services and local registration IDs are preserved on configuration updates.

Additional pure filter tests: python3 -m unittest discover -s tests
