# The image that freezes the CLI: Ubuntu 22.04, so the frozen libraries need no newer glibc than 22.04's,
# with a pinned standalone Python. The lib* packages are there for their licence texts (python_licences.py):
# that Python has the same libraries compiled in. The dependency layer depends only on this file and constraints.txt.
FROM ubuntu:22.04@sha256:74b12b11ffa550fba1929ad4d8d16533c34f6612728469671afba1b03b66881c

RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates curl binutils \
      libbz2-1.0 libedit2 libexpat1 libffi8 liblzma5 libmpdec3 libncursesw6 libsqlite3-0 libssl3 libuuid1 zlib1g \
 && rm -rf /var/lib/apt/lists/*

ARG PYTHON_URL=https://github.com/astral-sh/python-build-standalone/releases/download/20261110/cpython-3.12.16%2B20261110-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz
ARG PYTHON_SHA256=6a9e62dad033790aef722dbd370e0ce76ce17b73627ba3ae679f537049350b39
RUN curl -fsSL --retry 3 -o /tmp/python.tar.gz "$PYTHON_URL" \
 && echo "$PYTHON_SHA256  /tmp/python.tar.gz" | sha256sum -c - \
 && tar -xzf /tmp/python.tar.gz -C /opt \
 && rm /tmp/python.tar.gz \
 && /opt/python/bin/python3 -m venv /opt/venv

COPY constraints.txt /opt/constraints.txt
# World-writable because the build runs as the invoking user, so nothing it leaves behind is owned by root.
RUN /opt/venv/bin/pip install --no-cache-dir --disable-pip-version-check -r /opt/constraints.txt \
 && chmod -R a+rwX /opt/venv

LABEL cfab-packaging=freeze
