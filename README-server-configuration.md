# Reset and configuration security

See defaults/main.yml for complete commented `woodpecker_servers` examples (native and Docker) and associated agent configuration. Set `ciServer: true` on the host that should deploy the selected server entries.

Reset flags are documented in defaults/main.yml and default to false. Partial dictionaries are supported; omitted flags remain false. Select individual flags:

```yaml
woodpecker_reset:
  database: false
  server_data: false
  logs: false
  agent_registration: false
  confirm: false
```

For a complete reset of a managed PostgreSQL or SQLite installation with a configured logFile, explicitly enable all applicable categories:

```yaml
woodpecker_reset:
  database: true
  server_data: true
  logs: true
  agent_registration: true
  confirm: true
```

If no logFile is configured, leave logs false. Unmanaged PostgreSQL/MariaDB databases cannot be reset; leave database false for them. With SQLite, server_data requires database true. Agent registration reset deletes only the local registration file; it does not delete remote agent records or agent workspaces. Reset does not uninstall packages or delete system accounts. Run manually from an independent controller, back up first, and clear reset flags immediately after the run; the operation repeats on every invocation while enabled.

A server entry may override flags through server_reset. All destructive resets require confirmation; take backups first and remove reset flags after the run. Log reset requires logFile. Server Compose files are root-only by default and sensitive task output is suppressed. Set woodpecker_admin_group to an existing trusted Unix group to grant read-only access to generated server configuration, including secrets. Compose validates its configuration before replacing the file. Credentials are quoted and PostgreSQL URI components encoded. Docker administrators can still inspect container environment values.

## Version management

Set the same woodpecker_version across all servers and agents. The default woodpecker_version: latest selects the latest stable release when the role runs. For controlled upgrades pin woodpecker_version to X.Y.Z. No automatic update service or timer is installed. Latest is resolved on the controller for each enabled host, independently of other hosts or play batches. Pinned versions skip GitHub release API calls. All three components on a host use its resolved exact release. Pin the same release on all hosts when exact cross-host version consistency is required. Native packages require Debian-family facts and a matching official DEB in checksums.txt. dpkg --print-architecture selects the host package architecture; APT handles dependency installation. ARM64 detection is supported but releases without ARM64 DEBs (including v3.21.0) fail with a clear message; no unverified tarball fallback. The role verifies SHA-256 checksums before installation. Downgrades require explicit woodpecker_allow_downgrade: true for DEBs; server DB migrations may not support downgrades. Back up before upgrading.

## Supported forges

Each server must define exactly one forge's credentials. GitHub and GitLab keep their existing settings; Bitbucket Cloud and Bitbucket Data Center/Server are now supported for both native and Docker deployment.

Bitbucket Cloud (OAuth consumer key and secret):

    bitbucketId: "{{ vault_bitbucket_client_id }}"
    bitbucketSecret: "{{ vault_bitbucket_client_secret }}"

Bitbucket Data Center/Server (experimental in upstream Woodpecker):

    bitbucketDcUrl: https://bitbucket.example.org
    bitbucketDcClientId: "{{ vault_bitbucket_dc_client_id }}"
    bitbucketDcClientSecret: "{{ vault_bitbucket_dc_client_secret }}"
    bitbucketDcGitUsername: woodpecker
    bitbucketDcGitPassword: "{{ vault_bitbucket_dc_git_password }}"
    bitbucketDcScopeProjectAdmin: true

Use the Git service account required by the Data Center integration. The project-admin scope switch is optional; enable only when required. Configure OAuth and the callback URL using the server's public HTTPS URL followed by `/authorize` (see [Cloud](https://woodpecker-ci.org/docs/administration/configuration/forges/bitbucket) and [Data Center](https://woodpecker-ci.org/docs/administration/configuration/forges/bitbucket_datacenter)).

## Docker image builds

Images are built when missing or when copying their Dockerfile reports a change. Otherwise, the existing image is reused. Docker may reuse cached layers during a build. Changes to other build context files or remote base images do not trigger a rebuild. If a build fails after copying the Dockerfile while an older image still exists, manually rebuild the image or make another Dockerfile change to trigger a retry. Dockerfile is now capitalized; the old lowercase file is not removed automatically. Files and images are prepared before starting agents, but already-running agents are not drained.

## Network and database

A dedicated shared Docker bridge network is created before starting Docker servers only. Override the role's defaults globally or per server using network:

    network:
      name: woodpecker_ci
      subnet: 172.29.11.0/24
      gateway: 172.29.11.1

Choose non-overlapping networks. Existing networks with mismatched IPAM are rejected rather than recreated. Migrating an existing Compose service onto this network recreates the container: plan downtime. Ensure PostgreSQL listens on an accessible interface and firewall rules permit the intended subnet. Old HBA rules are retained for manual review rather than deleting potentially shared rules.

Database configuration uses a nested database dictionary only; unsupported fields are not detected or interpreted. SQLite is the default when database is omitted. With `managed: true`, the role provisions the PostgreSQL user and database on the selected database host, manages the intended authentication rule, validates it and reloads the selected cluster if needed. PostgreSQL must already be installed and running. Peer access as postgres, psycopg and Ansible access with suitable become privileges are required on that host. Set login_unix_socket and port for a non-default cluster.

Managed PostgreSQL example (Docker):

    database:
      driver: postgres
      managed: true
      host: host.docker.internal
      port: 5432
      name: woodpecker_ci
      user: woodpecker_ci
      password: "{{ vault_ci_db_password }}"

Managed PostgreSQL example (remote, native or Docker):

    database:
      driver: postgres
      managed: true
      host: db.example.org
      port: 5432
      name: woodpecker_ci
      user: woodpecker_ci
      password: "{{ vault_ci_db_password }}"
      hba_address: 192.0.2.10/32
      sslmode: verify-full

`host` is the database hostname or IP address reachable by Woodpecker and is also the automatic Ansible delegation target. Native loopback addresses and Docker's `host.docker.internal` select the current inventory host. For other addresses, Ansible connects to the specified host directly. Define that same name or address in the inventory when host-specific connection settings are required; otherwise the available default connection settings apply. An inaccessible database host causes provisioning to fail. A different address requires an explicit `hba_address` for the Woodpecker connection source, not the database's own address; for remote Docker connections this is typically the Woodpecker host's NAT egress address. The role does not configure PostgreSQL listening interfaces, TLS or firewalls. Use a linear play when sharing a PostgreSQL host and avoid simultaneous independent playbook runs changing its pg_hba.conf.

For independently provisioned PostgreSQL set `managed: false` (the default) and provide the same connection fields or a complete datasource; no administrative tasks are delegated. For MariaDB set driver: mariadb and provide the complete driver DSN as datasource, preferably via Vault. SQLite uses driver: sqlite3 (default when database is omitted). Unmanaged PostgreSQL/MariaDB databases cannot be reset by the role. SQLite data-directory reset also requires database reset. Changing database drivers does not migrate data.

Requirements: community.docker with Compose v2 and Buildx support, community.postgresql with sort_rules support, Docker Compose/Buildx on target, Python 3, and a running PostgreSQL cluster on the selected database host if managed. Back up before any migration or upgrade. Live integration tests are still required.


## Optional event-driven database backup (5.4)

Disabled by default. Enable globally or override with backup on a server entry:

    woodpecker_backup:
      enabled: true
      before_upgrade: true
      before_downgrade: true
      before_reset: true
      request: false
      directory: /var/backups/woodpecker
      retention_days: 30
      retention_count: 5

An existing Compose image tag or the recorded native version is inspected before server changes. Native deployments use the saved version and server environment to identify the previous installation. All configured server backups run before installing the shared native package. A version/image change or requested database/data reset triggers backup according to policy; request: true explicitly requests a backup on every invocation. No periodic scheduler is installed. A failed backup aborts deployment. First installation skips backup for missing local managed PostgreSQL or SQLite databases. For remote PostgreSQL, a requested backup needs an existing reachable database and valid credentials; otherwise the backup fails safely before provisioning or resetting it. The backup is a consistent logical database snapshot, not a full server filesystem backup. Existing workflow activity is not drained yet. Backups include a checksum and metadata; SQLite quick_check and PostgreSQL pg_restore --list are performed, not a full test restore. MariaDB checks successful dump and nonempty output; consistency requires transactional tables and no concurrent schema changes. Retention removes only marked completed backups older than retention_days beyond the newest retention_count; zero disables removal.

Backups are always stored on the Woodpecker server host. Locally managed PostgreSQL uses peer access as postgres (pg_dump, pg_restore, psql and runuser required). Remote managed PostgreSQL and unmanaged PostgreSQL are backed up over TCP from the Woodpecker host using the configured connection credentials (pg_dump and pg_restore required on that host). Explicit connection values can be supplied under database.backup_connection (name, host, port, user, password, sslmode and sslrootcert); an opaque datasource requires these explicit fields. The default TCP backup TLS policy is verify-full. Ensure the backup client is authorized and has the required CA certificate; if using Docker, the backup runs on the host, not inside the container. MariaDB requires mariadb-dump and explicit database.backup_connection (name, host, port, user, password, optional ssl_ca). Its backup connection verifies the server certificate. The role does not install database client tools. Database driver migrations require a separate backup of the OLD database; when changing connection information, explicitly configure backup_connection for the old database. No automatic restore or rollback is performed. Keep backups off-host as appropriate. The target path must not overlap role config, work or server data directories.


## Additional server container mounts

Optional server_volumes on a central server definition accepts a list of Compose short-syntax volume mappings, for example:

    server_volumes:
      - /opt/woodpecker/certs:/custom-certs:ro

These mount into the server container itself, unlike agent docker_volumes, which mounts into workflow step containers. Do not duplicate the role's existing certificate, data or log mount targets. Current agents are native systemd processes, not containers.


## Per-server configuration and data directories

Each server now has a private configuration directory derived from woodpecker_config_dir:

    /etc/woodpecker/servers/ci/docker-compose.yml
    /etc/woodpecker/servers/ci2/docker-compose.yml

By default directories are root-only (0700) and Compose files are root-only (0600). With woodpecker_admin_group they use root ownership, the configured group and modes 0750/0640 respectively. The Compose project name and service name remain unchanged, so the existing project is reused. Use the new project directory for manual Compose commands, e.g. docker compose -p ci -f /etc/woodpecker/servers/ci/docker-compose.yml ps.

Persistent server data is deliberately not moved. By default woodpecker_server_data_dir is null and existing /var/<name>-server paths remain in use. For new installations, or after manually migrating existing data, choose a common server data root:

    woodpecker_server_data_dir: /srv/woodpecker/servers

This generates /srv/woodpecker/servers/ci and /srv/woodpecker/servers/ci2. Choose a root separate from the agent working root and configuration root. Canonical paths without symlinks or '..' are required. The configured data directory is authoritative. The role does not inspect previous data mounts or directories. Ensure it contains the intended database before deployment. For a migration, stop the server, back up its data, move the data to the new location and remove the old container only (not its data or volumes), then run the role manually. Reset and SQLite backup use the same configured data path. No scheduler, drain service or automatic migration is installed. Server containers still use the existing root account; changing container UID/GID is a separate deployment/security concern.

## Read-only certificate mounts and bind addresses

The server's configured certificate and key are mounted read-only. This does not automatically reload renewed certificates. Optional per-server listen_address and rpc_listen_address accept a host IP address (IPv4 or unbracketed IPv6). If omitted, Docker retains its existing default publish behavior. For example, listen_address: '127.0.0.1' restricts the web port to host-local access; rpc_listen_address: '192.0.2.10' binds the gRPC port to a specific host interface. Use actual addresses assigned to the host. Existing gRPC remains plaintext until a TLS proxy is configured. Do not enable agent TLS against a plaintext listener. Changing published ports or mount options can recreate the server container; deploy manually during a maintenance window.

## Native and Docker server installation

Native systemd deployment is now the default. To keep an existing Docker server unchanged, explicitly select Docker globally or on that server.

    woodpecker_server_install_method: native
    woodpecker_server_https_port: 443
    woodpecker_server_grpc_port: 9000
    woodpecker_server_http_port: 8000

Per-server example (GitHub credentials and certificate paths are required as before):

    woodpecker_servers:
      - name: ci
        install_method: native
        domainName: example.org
        agentSecret: "{{ vault_ci_agent_secret }}"
        githubID: "{{ vault_ci_github_id }}"
        githubSecret: "{{ vault_ci_github_secret }}"
        sslCert: /etc/letsencrypt/live/ci.example.org/fullchain.pem
        sslKey: /etc/letsencrypt/live/ci.example.org/privkey.pem
        port: 8443
        rpcPort: 9001
        http_port: 8001
        database:
          driver: sqlite3

Omit the port fields to use the global defaults. Native HTTPS is configured with WOODPECKER_SERVER_ADDR_TLS, HTTP with WOODPECKER_SERVER_ADDR, and gRPC with WOODPECKER_GRPC_ADDR. The native HTTP listener defaults to 127.0.0.1:8000; HTTPS and gRPC bind all interfaces unless listen_address or rpc_listen_address is specified. Native HTTP binding can be overridden with http_listen_address. The public HTTPS URL includes the HTTPS port when nonstandard; override public_url explicitly when a reverse proxy provides a different external URL. Docker continues to map host HTTPS/gRPC ports to container ports 443/9000. Native HTTP port configuration is not used by the Docker server. Agent gRPC defaults to 9000, or the configured global/per-server rpcPort.

Native managed PostgreSQL defaults to 127.0.0.1:5432; use ::1 for IPv6 if needed. Local Docker-managed PostgreSQL defaults to host.docker.internal and the configured bridge subnet. For any other database address, supply hba_address; the role automatically delegates administration to database.host. Docker-only network and server_volumes options are rejected for native servers. The nested database mapping remains the only supported database configuration format.

Native instances use separate systemd units, dedicated non-root accounts, root-only environment files by default (0640 for the configured administrator group if enabled) and private data directories. systemd LoadCredential supplies the configured certificate/key without granting the agent or server account access to the original key files; systemd 247 or newer is required. Native logs go to journald unless logFile is set, in which case they go beneath the instance data directory's logs/ directory. Direct web HTTPS does not provide gRPC encryption: configure a TLS proxy before enabling secure gRPC on agents. Certificate renewal reloads and automated migration are not implemented.

Before switching an existing Docker deployment to native (or vice versa), stop it, back up its database and files, manually migrate its data and permissions, and archive/remove the old unit or Compose configuration/container. The administrator is responsible for stopping/removing competing services and selecting the intended data directory; the role does not detect previous installation methods or automatically migrate them. It does not delete previous deployment files or data merely because the default method changed. Native package updates are shared by all configured native servers; perform maintenance with all affected native instances in the inventory. APT installation suppresses automatic package service starts; named services are started by the role. Ensure the standalone package-provided server service is disabled when using named instances. The package must be available with a published checksum for the target architecture. No live deployment validation has been performed.

## Validation during deployment

Normal deployments validate the declared configuration, canonical/non-overlapping data paths and configured certificates. Existing Docker network validation remains because modifying a shared bridge can affect other workloads. No Docker commands or container discovery are performed by native server preflight. Checks for existing data mounts, obsolete configuration paths and alternative installations are deliberately omitted. Explicit resets still stop the declared service first; backups, if enabled, run before package changes. Backup inspections are limited to the selected installation method and are necessary to determine the configured backup policy.
