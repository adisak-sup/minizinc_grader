# Sandbox image: MiniZinc bundle only (DESIGN 4A.5). The bundle is downloaded at build time and
# verified by checksum; no solver binaries live in the repository.
FROM debian:bookworm-slim AS fetch
ARG MZN_VERSION=2.11.0
ARG MZN_SHA256=91d8d806ed632e5ff6d911c2773cdc3fce9549f0147b39477524c11b22e858fe
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL -o /tmp/mz.tgz \
      "https://github.com/MiniZinc/MiniZincIDE/releases/download/${MZN_VERSION}/MiniZincIDE-${MZN_VERSION}-x86_64-linux-gnu.tgz" \
 && echo "${MZN_SHA256}  /tmp/mz.tgz" | sha256sum -c - \
 && mkdir /opt/minizinc && tar -xzf /tmp/mz.tgz -C /opt/minizinc --strip-components=1 \
 && rm -f /opt/minizinc/bin/MiniZincIDE /opt/minizinc/MiniZincIDE.sh /tmp/mz.tgz

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libegl1 libfontconfig1 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 1000 --no-create-home --shell /usr/sbin/nologin runner
COPY --from=fetch /opt/minizinc /opt/minizinc
COPY run-job /usr/local/bin/run-job
# LD_LIBRARY_PATH is set only for the job itself (run-job), not for the base system tools
ENV PATH=/opt/minizinc/bin:$PATH \
    QT_QPA_PLATFORM=offscreen \
    HOME=/tmp
USER 1000:1000
WORKDIR /work
# fail the build if the bundle or a solver used in class is broken
RUN export LD_LIBRARY_PATH=/opt/minizinc/lib && minizinc --version && minizinc --solvers | grep -E 'gecode|chuffed|cp-sat|highs|coin-bc' \
 && printf 'var 1..3: x; constraint x > 1; solve minimize x;\n' > /tmp/t.mzn \
 && for s in gecode chuffed cp-sat highs; do minizinc --solver $s /tmp/t.mzn | grep -q 'x = 2' || exit 1; done \
 && rm /tmp/t.mzn
ENTRYPOINT []
