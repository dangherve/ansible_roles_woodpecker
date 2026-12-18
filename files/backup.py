#!/usr/bin/env python3
"""Opt-in database backup before a server deployment. Run as root on server."""
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile


def call(args, *, env=None, output=None, data=None):
    return subprocess.run(args, check=True, env=env, input=data,
                          stdout=output if output is not None else subprocess.PIPE,
                          stderr=subprocess.PIPE).stdout


def version(image):
    match = re.search(r":v?(\d+)\.(\d+)\.(\d+)$", image or "")
    return tuple(map(int, match.groups())) if match else None


def existing_container(name):
    ids = call(["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=" + name,
                "--filter", "label=com.docker.compose.service=" + name + "-woodpecker-server"]).decode().splitlines()
    if len(ids) > 1:
        raise RuntimeError("Ambiguous existing server containers")
    if not ids:
        return None
    return json.loads(call(["docker", "inspect", ids[0]]))[0]["Config"]


def existing_native(config):
    directory = Path(config["config_dir"]) / "servers" / config["server"]
    env = directory / "server.env"
    if not env.is_file():
        return None
    version_file = directory / "version"
    installed = version_file.read_text().strip() if version_file.is_file() else "unknown"
    # Only the nonsecret driver is read from the previous environment.
    driver = "sqlite3"
    for line in env.read_text().splitlines():
        if line.startswith("WOODPECKER_DATABASE_DRIVER="):
            driver = line.split("=", 1)[1].strip('"')
    return {"Image": "native:v" + installed,
            "Env": ["WOODPECKER_DATABASE_DRIVER=" + driver]}


def driver_name(value):
    return {"sqlite": "sqlite3", "mariadb": "mysql"}.get(value, value)


def reason_for(policy, reset, current, desired):
    if policy["request"]:
        return "manual"
    if policy["before_reset"] and (reset["database"] or reset["server_data"]):
        return "reset"
    if current and current != desired:
        old, new = version(current), version(desired)
        if old is not None and new is not None and new < old:
            return "downgrade" if policy["before_downgrade"] else None
        if old is None or new is None:
            return "image-change" if policy["before_upgrade"] or policy["before_downgrade"] else None
        return "upgrade" if policy["before_upgrade"] else None
    return None


def sqlitedump(source, target):
    if not source.is_file():
        return False
    src = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst, pages=256, sleep=0.1)
        if dst.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise RuntimeError("SQLite verification failed")
    finally:
        dst.close()
        src.close()
    return True


def pgdump(db, target, existing):
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("PG"):
            env.pop(key)
    override = db.get("backup_connection", {})
    conn = {**db, **override}
    # Local managed databases use peer authentication. Remote managed databases
    # are dumped over TCP from the Woodpecker server, just like external ones.
    managed = db["managed"] and not db.get("_remote", False) and not override
    name = conn.get("name")
    if not name or not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
        raise ValueError("Set a valid PostgreSQL backup database name")
    if managed:
        prefix = ["runuser", "-u", "postgres", "--"]
        opts = ["--port", str(conn["port"])]
        if conn.get("login_unix_socket"):
            opts += ["--host", conn["login_unix_socket"]]
        result = call(prefix + ["psql", "-X", "-At", "-d", "postgres", "--set", "ON_ERROR_STOP=1",
                                "--set", "dbname=" + name] + opts,
                      env=env, data=b"SELECT 1 FROM pg_database WHERE datname = :'dbname';\n")
        if result.strip() != b"1":
            if existing:
                raise RuntimeError("Configured database is missing for existing server")
            return False
    else:
        prefix = []
        if db.get("datasource") and not override:
            raise ValueError("External PostgreSQL datasource requires backup_connection")
        if not all(conn.get(k) for k in ("host", "user", "password", "port")):
            raise ValueError("Incomplete external PostgreSQL backup_connection")
        opts = ["--host", str(conn["host"]), "--port", str(conn["port"]), "--username", str(conn["user"])]
        env["PGPASSWORD"] = str(conn["password"])
        env["PGSSLMODE"] = str(conn.get("sslmode", "verify-full"))
        if conn.get("sslrootcert"):
            env["PGSSLROOTCERT"] = str(conn["sslrootcert"])
    with target.open("xb") as out:
        call(prefix + ["pg_dump", "--no-password", "--format=custom", "--dbname", name] + opts,
             env=env, output=out)
    call(["pg_restore", "--list", str(target)], env=env, output=subprocess.DEVNULL)
    return True


def mysql_option(value):
    value = str(value)
    if any(c in value for c in "\r\n\0"):
        raise ValueError("Invalid MySQL connection value")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def mysqldump(db, target, temp):
    conn = db.get("backup_connection", {})
    if not all(conn.get(k) for k in ("host", "user", "password", "name")):
        raise ValueError("MariaDB backup requires explicit backup_connection")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", conn["name"]):
        raise ValueError("Invalid MySQL database name")
    client = shutil.which("mariadb-dump")
    if not client:
        raise RuntimeError("Install the mariadb-dump client on the server host")
    config = temp / ".mysql-client.cnf"
    try:
        settings = {k: conn[k] for k in ("host", "user", "password")}
        settings["port"] = conn.get("port", 3306)
        settings["protocol"] = "tcp"
        settings["ssl-verify-server-cert"] = "1"
        if conn.get("ssl_ca"):
            settings["ssl-ca"] = conn["ssl_ca"]
        config.write_text("[client]\n" + "".join(k + "=" + mysql_option(v) + "\n" for k, v in settings.items()))
        config.chmod(0o600)
        with target.open("xb") as out:
            call([client, "--defaults-extra-file=" + str(config), "--single-transaction",
                  "--quick", "--routines", "--events", "--triggers", "--databases", conn["name"]],
                 output=out)
    finally:
        config.unlink(missing_ok=True)
    if target.stat().st_size == 0:
        raise RuntimeError("Empty MariaDB backup")
    return True


def checksum(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
        return h.hexdigest()


def retention(root, count, days):
    # Only completed backups marked by this script, never arbitrary directories.
    if count <= 0 or days <= 0:
        return
    candidates = []
    for path in root.iterdir():
        if path.is_symlink() or not path.is_dir() or not path.name.startswith("backup-"):
            continue
        try:
            marker = json.loads((path / "metadata.json").read_text())
            if marker.get("format") == "woodpecker-backup-v1":
                candidates.append((float(marker["timestamp"]), path))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    cutoff = dt.datetime.now(dt.timezone.utc).timestamp() - days * 86400
    for stamp, path in sorted(candidates, reverse=True)[count:]:
        if stamp < cutoff:
            shutil.rmtree(path)


def main(config):
    os.umask(0o077)
    name, db, policy = config["server"], config["db"], config["policy"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise ValueError("Invalid server name")
    for flag in ("enabled", "request", "before_upgrade", "before_downgrade", "before_reset"):
        if type(policy[flag]) is not bool:
            raise ValueError("Backup policy flags must be booleans")
    if not policy["enabled"]:
        return
    current = existing_native(config) if config["install_method"] == "native" else existing_container(name)
    current_image = current["Image"] if current else None
    reason = reason_for(policy, config["reset"], current_image, config["desired_image"])
    if not reason:
        print("BACKUP_NOT_REQUIRED")
        return
    driver = driver_name(db["driver"])
    if current:
        current_env = dict(x.split("=", 1) for x in current.get("Env", []) if "=" in x)
        if driver_name(current_env.get("WOODPECKER_DATABASE_DRIVER", "sqlite3")) != driver:
            raise RuntimeError("Database driver change requires a separate backup of the old database")
    backup_dir = Path(policy["directory"])
    if not backup_dir.is_absolute():
        raise ValueError("Backup root must be absolute")
    root = (backup_dir / name).resolve()
    for protected in (Path(config["data_dir"]), Path(config["config_dir"]), Path(config["work_dir"])):
        protected = protected.resolve()
        if root == protected or protected in root.parents or root in protected.parents:
            raise ValueError("Backup directory must be separate from managed data/config/work directories")
    count, days = int(policy["retention_count"]), int(policy["retention_days"])
    if count < 0 or days < 0:
        raise ValueError("Invalid backup retention")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.chmod(0o700)
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = dt.datetime.now(dt.timezone.utc)
        stage = Path(tempfile.mkdtemp(prefix=".incomplete-", dir=root))
        try:
            if driver == "sqlite3":
                target = stage / "database.sqlite"
                created = sqlitedump(Path(config["data_dir"]) / "woodpecker.sqlite", target)
                if not created and current:
                    raise RuntimeError("SQLite database missing for existing server")
            elif driver == "postgres":
                target = stage / "database.dump"
                created = pgdump(db, target, current is not None)
            elif driver == "mysql":
                target = stage / "database.sql"
                created = mysqldump(db, target, stage)
            else:
                raise ValueError("Unsupported database driver")
            if not created:
                print("BACKUP_NO_EXISTING_DATABASE")
                return
            target.chmod(0o600)
            (stage / "SHA256SUMS").write_text(checksum(target) + "  " + target.name + "\n")
            (stage / "metadata.json").write_text(json.dumps({
                "format": "woodpecker-backup-v1", "server": name, "driver": driver,
                "previous_image": current_image, "desired_image": config["desired_image"],
                "timestamp": now.timestamp(), "reason": reason}, indent=2) + "\n")
            final = root / ("backup-" + now.strftime("%Y%m%dT%H%M%S%fZ"))
            stage.rename(final)
            retention(root, count, days)
            print("BACKUP_CREATED")
        finally:
            if stage.exists():
                shutil.rmtree(stage)


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as source:
        main(json.load(source))
