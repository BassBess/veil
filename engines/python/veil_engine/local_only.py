"""Guards for local worker entrypoints. An audit hook covers Python networking."""
import os
import sys


def offline():
    # Explicit downloads use their own entry point. Apply these defaults
    # before importing optional model libraries and in spawned children.
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      TRANSFORMERS_OFFLINE="1", DO_NOT_TRACK="1", ORT_DISABLE_TELEMETRY="1")

    def reject_network(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
                     "socket.gethostbyaddr", "socket.getnameinfo", "socket.sendto", "socket.sendmsg", "socket.bind"}:
            raise RuntimeError("Network access is disabled during local inference.")

    sys.addaudithook(reject_network)


def limit_document_worker():
    if sys.platform != "linux":
        return
    import resource
    for kind, bound in ((resource.RLIMIT_AS, 1_610_612_736), (resource.RLIMIT_CPU, 85)):
        soft, hard = resource.getrlimit(kind)
        if hard != resource.RLIM_INFINITY:
            bound = min(bound, hard)
        if soft != resource.RLIM_INFINITY:
            bound = min(bound, soft)
        resource.setrlimit(kind, (bound, hard))
