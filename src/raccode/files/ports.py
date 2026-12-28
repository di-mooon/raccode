"""Public facts of files/api.py about images and servers: the port a server listens on, the variables an image reads.
Python 3.10+, standard library only."""
import posixpath
import re

# ports the images listen on, from EXPOSE of their Dockerfiles and their pages on Docker Hub
IMAGE_PORTS = {
    "postgres": (5432,), "postgis/postgis": (5432,), "pgvector/pgvector": (5432,), "timescale/timescaledb": (5432,),
    "mysql": (3306, 33060), "mariadb": (3306,), "redis": (6379,), "valkey": (6379,), "valkey/valkey": (6379,),
    "memcached": (11211,), "mongo": (27017,), "adminer": (8080,), "nginx": (80,), "httpd": (80,),
    "nginxinc/nginx-unprivileged": (8080,),
    "rabbitmq": (4369, 5671, 5672, 15671, 15672, 15691, 15692, 25672, 1883, 5552, 61613),
    "elasticsearch": (9200, 9300), "opensearchproject/opensearch": (9200, 9300, 9600, 9650),
    "clickhouse/clickhouse-server": (8123, 9000, 9004, 9005, 9009),
    "dpage/pgadmin4": (80, 443), "grafana/grafana": (3000,), "prom/prometheus": (9090,),
    "axllent/mailpit": (8025, 1025, 1110), "mailhog/mailhog": (8025, 1025),
}
# they serve one protocol: another published port is dead even when the first one is right
ONE_PORT_IMAGES = frozenset(("postgres", "postgis/postgis", "pgvector/pgvector", "timescale/timescaledb", "mariadb", "redis", "valkey",
                             "valkey/valkey", "memcached", "mongo"))
# the servers of these images: options after the name do not make them another program
OWN_SERVERS = frozenset(("postgres", "mysqld", "mariadbd", "redis-server", "valkey-server", "memcached", "mongod", "docker-entrypoint.sh"))
# an option, a file or a variable that can give the server another port
SERVER_PORT_NAMES = frozenset(("PGPORT", "MYSQL_TCP_PORT", "PGADMIN_LISTEN_PORT", "GF_SERVER_HTTP_PORT", "RABBITMQ_NODE_PORT",
                               "MP_UI_BIND_ADDR", "MP_SMTP_BIND_ADDR", "MH_UI_BIND_ADDR", "MH_SMTP_BIND_ADDR"))
PORT_VARIABLE = re.compile(r"PORT|ADDR|LISTEN|CONFIG_?(?:FILE|PATH|DIR)", re.IGNORECASE)   # also http.port of Elasticsearch
OTHER_PORT = re.compile(r"port|config|\.(?:conf|cnf|ini|toml|xml)\b|\A-p|:\d|\$", re.IGNORECASE)
# variables the official images read at the start, from their pages on Docker Hub
IMAGE_VARIABLES = {
    "postgres": ("POSTGRES_", frozenset(("PASSWORD", "USER", "DB", "INITDB_ARGS", "INITDB_WALDIR", "HOST_AUTH_METHOD"))),
    "mysql": ("MYSQL_", frozenset(("ROOT_PASSWORD", "ROOT_HOST", "DATABASE", "USER", "PASSWORD", "ALLOW_EMPTY_PASSWORD",
                                   "RANDOM_ROOT_PASSWORD", "ONETIME_PASSWORD", "INITDB_SKIP_TZINFO"))),
}
# variables these images set whose names do not have the name of the image in them, from ENV of their Dockerfiles
IMAGE_ENVIRONMENT = {
    "golang": ("GOTOOLCHAIN", "GOPATH", "GOLANG_VERSION"), "mongo": ("GLIBC_TUNABLES", "JSYAML_CHECKSUM"),
    "nginx": ("DYNPKG_RELEASE", "NJS_RELEASE", "PKG_RELEASE"), "node": ("YARN_VERSION",),
    "php": ("GPG_KEYS", "PHPIZE_DEPS", "APACHE_CONFDIR", "APACHE_ENVVARS"),
    "postgres": ("DOCKER_PG_LLVM_DEPS", "PGDATA", "PG_MAJOR", "PG_SHA256"), "python": ("GPG_KEY",),
    "ruby": ("BUNDLE_APP_CONFIG", "BUNDLE_SILENCE_ROOT_WARNING"),
    "tomcat": ("CATALINA_BASE", "CATALINA_HOME", "CATALINA_TMPDIR", "JRE_HOME", "LD_LIBRARY_PATH"),
}
# https://github.com/docker-library/official-images/tree/master/library
# none of them has a HEALTHCHECK: https://github.com/docker-library/faq#healthcheck
OFFICIAL_IMAGES = frozenset((
    "adminer", "almalinux", "alpine", "amazoncorretto", "amazonlinux", "bash", "buildpack-deps", "busybox", "caddy", "cassandra",
    "centos", "clojure", "composer", "couchdb", "debian", "eclipse-mosquitto", "eclipse-temurin", "elasticsearch", "elixir", "erlang",
    "fedora", "flink", "golang", "gradle", "haproxy", "httpd", "influxdb", "julia", "kibana", "logstash", "mariadb", "maven",
    "memcached", "mongo", "mongo-express", "mysql", "nats", "nginx", "node", "openjdk", "perl", "php", "postgres", "pypy", "python",
    "rabbitmq", "redis", "registry", "rockylinux", "ruby", "rust", "swift", "telegraf", "tomcat", "traefik", "ubuntu", "valkey",
    "varnish", "vault", "wordpress", "zookeeper"))
# sh of these is bash, and bash -c replaces itself with its last command
BASH_AS_SH = frozenset(("almalinux", "amazonlinux", "centos", "fedora", "rockylinux", "amazoncorretto"))
# names an image or a CI runner sets by custom: a value nobody sees in the repository
ENVIRONMENT_NAME = re.compile(r"\A(?:PATH|HOME|USER|LOGNAME|PWD|OLDPWD|SHELL|TERM|LANG|LANGUAGE|LC_\w+|TZ|HOSTNAME|TMPDIR|EDITOR|DEBIAN_FRONTEND)\Z"
                              r"|(?:\A|_)(?:HOME|ROOT|DIR|VERSION|OPTS)\Z|PATH\Z")
WAITING_SERVICES = frozenset(("postgres", "postgis", "pgvector", "timescaledb", "mysql", "mariadb", "mongo", "rabbitmq",
                              "elasticsearch", "opensearch", "kafka", "cp-kafka", "clickhouse-server", "mssql-server"))
SERVER_NAMES = ("gunicorn", "uvicorn", "daphne", "hypercorn", "granian")
PORT_OPTIONS = {
    "gunicorn": ("-b", "--bind"), "uvicorn": ("--port",), "daphne": ("-p", "--port"), "hypercorn": ("-b", "--bind"),
    "granian": ("--port",),
}
CONFIG_OPTIONS = {"gunicorn": ("-c", "--config"), "hypercorn": ("-c", "--config"), "daphne": ("-e", "--endpoint", "-u", "-f"),
                  "uvicorn": ("--uds", "--fd", "--env-file"), "granian": ("--uds", "--env-files")}
RUNNERS = frozenset(("uv", "poetry", "pipenv", "run", "python", "python3", "-m", "exec", "--no-sync", "--frozen", "opentelemetry-instrument",
                     "ddtrace-run", "newrelic-admin", "run-program", "--"))


def image_name(image):
    """The last part of an image reference without the tag and the digest: docker.io/library/postgres:16 is postgres."""
    return re.split(r"[:@]", image.rsplit("/", 1)[-1])[0]


def full_name(image):
    """The image reference without Docker Hub, the tag and the digest: docker.io/library/postgres:16 is postgres."""
    return re.split(r"[:@]", re.sub(r"\A(?:docker\.io/)?(?:library/)?", "", image))[0]


def image_ports(image, command, environment, mounts):
    """The ports the image listens on when nothing in the service can change them, else ()."""
    name = full_name(image)
    if name not in IMAGE_PORTS or any(PORT_VARIABLE.search(variable) for variable in environment):
        return ()
    if command and not (command[0].startswith("-") or posixpath.basename(command[0]) in OWN_SERVERS):
        return ()
    if name == "prom/prometheus":   # its config file has no port
        return () if any("listen-address" in word for word in command) else IMAGE_PORTS[name]
    if any(OTHER_PORT.search(word) for word in command) or any(re.search(r"\.(?:conf|cnf|ini|xml)\b|/etc/|/conf\b", text) for text in mounts):
        return ()
    return IMAGE_PORTS[name]


def is_official(image):
    """An image of the Docker Hub library. Another name without an organisation is an image somebody built locally."""
    return full_name(image) in OFFICIAL_IMAGES


def server_command(words):
    """(server name, its arguments) of a command that starts a known server, else ("", [])."""
    position = 0
    while position < len(words):
        name = posixpath.basename(words[position])
        if name in SERVER_NAMES:
            return name, words[position + 1:]
        if name == "manage.py" and words[position + 1:position + 2] == ["runserver"]:
            return "runserver", words[position + 2:]
        if name not in RUNNERS:
            return "", []
        position += 1
    return "", []


def listening_port(words):
    """The port of the server these words start; None when they do not say it for sure."""
    name, arguments = server_command(words)
    if not name:
        return None
    if name == "runserver":
        address = next((word for word in arguments if not word.startswith("-")), "")
        if not address:
            return 8000
        match = re.search(r"(?:\A|:)(\d+)\Z", address)
        return int(match.group(1)) if match else 8000 if re.fullmatch(r"[\d.]+|\[.*\]", address) else None
    if any(word.split("=")[0] in CONFIG_OPTIONS[name] for word in arguments):
        return None
    ports = []
    for position, word in enumerate(arguments):
        option, equals, value = word.partition("=")
        for known in PORT_OPTIONS[name]:
            if option == known:
                value = value if equals else "".join(arguments[position + 1:position + 2])
            elif len(known) == 2 and word.startswith(known) and not word.startswith("--"):
                value = word[2:]
            else:
                continue
            match = re.search(r"(?:\A|:)(\d+)\Z", value)
            if not match:
                return None   # a variable, a socket
            ports.append(int(match.group(1)))
    if len(ports) > 1:
        return None
    # without the option the port comes from PORT, GUNICORN_CMD_ARGS, UVICORN_PORT or a config file, not only from the default
    return ports[0] if ports else None
