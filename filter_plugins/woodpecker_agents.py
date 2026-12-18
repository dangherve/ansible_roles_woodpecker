"""Normalize the new inventory syntax without side effects."""
from collections.abc import Mapping
from copy import deepcopy
import hashlib
import re
from ansible.errors import AnsibleFilterError


def fail(message):
    raise AnsibleFilterError(message)


def mapping(value, label):
    if not isinstance(value, Mapping):
        fail(label + " must be a mapping")
    return dict(value)


def sequence(value, label):
    if not isinstance(value, list):
        fail(label + " must be a list")
    return value


def merge(*values):
    result = {}
    for value in values:
        for key, item in value.items():
            if isinstance(item, Mapping) and isinstance(result.get(key), Mapping):
                result[key] = merge(result[key], item)
            else:
                result[key] = deepcopy(item)
    return result


def without(value, *keys):
    return {key: item for key, item in value.items() if key not in keys}


def backends(value):
    result = {}
    for entry in sequence(value, "backends"):
        config = {"name": entry} if isinstance(entry, str) else mapping(entry, "backend")
        name = config.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
            fail("Invalid backend name")
        instance = config.get("instance")
        if "instance" in config:
            safe_name(instance, "backend instance", r"[A-Za-z0-9][A-Za-z0-9_-]*")
        key = (name, instance)
        if key in result:
            fail("Duplicate backend/instance in one definition: " + name +
                 ("/" + instance if instance else ""))
        if "enabled" in config and not isinstance(config["enabled"], bool):
            fail("Backend enabled must be a boolean")
        if "backend" in config:
            fail("Use name inside backends entries, not backend")
        result[key] = without(config, "name", "instance")
    return result


def integer(value, label, minimum, maximum):
    if isinstance(value, bool) or not re.fullmatch(r"[0-9]+", str(value)):
        fail(label + " must be an integer")
    result = int(value)
    if not minimum <= result <= maximum:
        fail(label + " out of range")
    return result


def safe_name(value, label, pattern):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        fail("Invalid " + label)
    return value


def string_list(value, label):
    if not isinstance(value, list) or any(not isinstance(v, str) or not v for v in value):
        fail(label + " must be a list of nonempty strings")
    return value


def normalize_agents(entries, servers, profiles, defaults, backend_defaults,
                     systemd_defaults, default_profile, hostname, port_base, port_count, default_rpc_port=9000):
    registry = {}
    for server in sequence(servers, "woodpecker_servers"):
        server = mapping(server, "server")
        name = safe_name(server.get("name"), "server name", r"[A-Za-z0-9][A-Za-z0-9_.-]*")
        if name in registry:
            fail("Duplicate server: " + name)
        registry[name] = server
    profiles = mapping(profiles, "woodpecker_agent_profiles")
    defaults = mapping(defaults, "woodpecker_agent_defaults")
    backend_defaults = mapping(backend_defaults, "woodpecker_agent_backend_defaults")
    systemd_defaults = mapping(systemd_defaults, "woodpecker_agent_systemd_defaults")
    port_base = integer(port_base, "port base", 1, 65535)
    port_count = integer(port_count, "port count", 1, 65535 - port_base + 1)
    result, names, ports, identities = [], set(), set(), set()
    for raw in sequence(entries, "woodpecker_agents"):
        entry = mapping(raw, "agent definition")
        if "backend" in entry or "instance" in entry or ("name" in entry) == ("servers" in entry):
            fail("Use name or servers with backends/profile; legacy backend syntax is not supported")
        selected = [entry["name"]] if "name" in entry else string_list(entry["servers"], "servers")
        if not selected or len(set(selected)) != len(selected):
            fail("Empty or duplicate server selection")
        profile_name = entry.get("profile", default_profile)
        profile = {}
        if profile_name is not None:
            if not isinstance(profile_name, str) or profile_name not in profiles:
                fail("Unknown agent profile")
            profile = mapping(profiles[profile_name], "profile")
            if any(key in profile for key in ("name", "servers", "profile", "backend", "instance")):
                fail("Profiles cannot select servers or a singular backend")
        profile_backends = backends(profile.get("backends", []))
        entry_backends = backends(entry.get("backends", []))
        keys = list(dict.fromkeys([*profile_backends, *entry_backends]))
        if not keys:
            if "backends" in entry or "backends" in profile:
                fail("Select at least one backend")
            keys = [("docker", None)]
        common_profile = without(profile, "backends")
        common_entry = without(entry, "name", "servers", "profile", "backends")
        if ("clientName" in common_profile or "clientName" in common_entry or
                "agent_hostname" in common_profile or "agent_hostname" in common_entry) and len(selected) * len(keys) != 1:
            fail("Explicit clientName/agent_hostname requires one server and one backend")
        for server_name in selected:
            if server_name not in registry:
                fail("Unknown server: " + str(server_name))
            for backend, instance in keys:
                bp = profile_backends.get((backend, instance), {})
                be = entry_backends.get((backend, instance), {})
                if not be.get("enabled", bp.get("enabled", True)):
                    continue
                config = merge(defaults, registry[server_name], backend_defaults.get(backend, {}),
                               common_profile, without(bp, "enabled"), common_entry, without(be, "enabled"))
                config.update(name=server_name, backend=backend, instance=instance)
                state = config.get("state", "present")
                if state not in ("present", "stopped", "absent", "unmanaged"):
                    fail("Invalid agent state")
                default_name = server_name + "_" + backend
                if instance is not None:
                    default_name += "_" + instance
                client = safe_name(config.get("clientName", default_name), "clientName", r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
                if client in names:
                    fail("Duplicate clientName: " + client)
                names.add(client)
                config["clientName"] = client
                config["state"] = state
                if state in ("absent", "unmanaged"):
                    result.append(config)
                    continue
                port = integer(config.get("healthcheck_port", port_base + int(hashlib.sha1(client.encode()).hexdigest(), 16) % port_count), "healthcheck port", 1, 65535)
                if port in ports:
                    fail("Duplicate healthcheck port: " + str(port))
                ports.add(port)
                config["healthcheck_port"] = port
                config["max_workflows"] = integer(config.get("max_workflows", 1), "max_workflows", 1, 2147483647)
                config["rpcPort"] = integer(config.get("rpcPort", default_rpc_port), "rpcPort", 1, 65535)
                if not isinstance(config.get("domainName"), str) or not config["domainName"]:
                    fail("Missing domainName for " + client)
                identity_name = hostname + "_" + backend
                if instance is not None:
                    identity_name += "_" + instance
                identity = safe_name(config.get("agent_hostname", identity_name), "agent_hostname", r"[A-Za-z0-9][A-Za-z0-9_.-]*")
                if (server_name, identity) in identities:
                    fail("Duplicate agent identity on server")
                identities.add((server_name, identity))
                config["agent_hostname"] = identity
                account = "wp-" + hashlib.sha256(client.encode()).hexdigest()[:16]
                config["user"] = safe_name(config.get("user", account), "agent user", r"[a-z_][a-z0-9_-]{0,31}")
                config["group"] = safe_name(config.get("group", config["user"]), "agent group", r"[a-z_][a-z0-9_-]{0,31}")
                config["supplementary_groups"] = [safe_name(g, "supplementary group", r"[a-z_][a-z0-9_-]{0,31}") for g in string_list(config.get("supplementary_groups", []), "supplementary_groups")]
                for key in ("manage_account", "grpc_secure", "grpc_skip_verify"):
                    if not isinstance(config.get(key), bool):
                        fail(key + " must be a boolean")
                systemd = merge(systemd_defaults, mapping(config.get("systemd", {}), "systemd"))
                if systemd.get("restart") not in ("always", "on-failure", "no"):
                    fail("Invalid systemd restart policy")
                for key in ("restart_sec", "timeout_stop_sec"):
                    systemd[key] = integer(systemd.get(key), key, 1, 86400)
                config["systemd"] = systemd
                mode = config.get("registration", "shared")
                if mode not in ("shared", "individual"):
                    fail("Use shared or individual registration")
                credential_key = "agent_token" if mode == "individual" else "agentSecret"
                config["registration"] = mode
                config.pop("_agent_credential", None)
                config.pop("_shared_secret_server", None)
                if credential_key in config:
                    secret = config[credential_key]
                    if not isinstance(secret, str) or not secret or "\n" in secret or "\r" in secret:
                        fail("Invalid agent credential for " + client)
                    config["_agent_credential"] = secret
                elif mode == "shared":
                    config["_shared_secret_server"] = (server_name + "." + config["domainName"]).rstrip(".").lower()
                else:
                    api_token = config.get("api_token")
                    if not isinstance(api_token, str) or not api_token or "\n" in api_token or "\r" in api_token:
                        fail("Automatic individual registration requires api_token for " + client)
                labels = config.get("label", "")
                if not isinstance(labels, str) or "\n" in labels or "\r" in labels:
                    fail("label must be a comma-separated string")
                labels = [x.strip() for x in labels.split(",") if x.strip()]
                # Structured labels merge by key through profiles and overrides.
                for key, value in mapping(config.get("labels", {}), "labels").items():
                    safe_name(key, "label key", r"[A-Za-z0-9][A-Za-z0-9_.-]*")
                    if not isinstance(value, (str, int, bool)):
                        fail("Label values must be strings, integers or booleans")
                    value = str(value).lower() if isinstance(value, bool) else str(value)
                    if not value or any(c in value for c in ',=\r\n"\\'):
                        fail("Invalid label value")
                    labels = [x for x in labels if x.lstrip("!").split("=", 1)[0] != key]
                    labels.append(key + "=" + value)
                if not any(x.lstrip("!").split("=", 1)[0] == "hostname" for x in labels):
                    labels.append("hostname=" + hostname)
                if backend == "local":
                    labels = [x for x in labels if x.lstrip("!").split("=", 1)[0] != "backend"]
                    labels.append("!backend=local")
                config["label"] = ",".join(labels)
                if "docker_volumes" in config:
                    volumes = config["docker_volumes"]
                    if backend != "docker":
                        fail("docker_volumes is only supported for Docker agents")
                    if isinstance(volumes, list):
                        volumes = ",".join(string_list(volumes, "docker_volumes"))
                    if not isinstance(volumes, str) or "\n" in volumes or "\r" in volumes:
                        fail("docker_volumes must be a string or list of strings")
                    config["docker_volumes"] = volumes
                result.append(config)
    return result


class FilterModule:
    def filters(self):
        return {"woodpecker_normalize_agents": normalize_agents}
