FROM ubuntu:24.04@sha256:33ceb71981b602c1a7443a53469e4dba065f7503eab3078a2d7a57a2ab987517
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    libssl3t64 libstdc++6 libgcc-s1 && rm -rf /var/lib/apt/lists/*
COPY --chown=0:0 bin/ /opt/redis/bin/
COPY --chown=0:0 lib/ /opt/redis/lib/
COPY --chown=0:0 redis.conf SHA256SUMS COPYING /opt/redis/
ENV PATH="/opt/redis/bin:${PATH}"
WORKDIR /opt/redis
RUN sha256sum -c SHA256SUMS && redis-server -v && redis-cli -v
USER 65534:65534
WORKDIR /tmp
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 CMD redis-cli ping | grep -q PONG
ENTRYPOINT ["/opt/redis/bin/redis-server"]
CMD ["/opt/redis/redis.conf"]
