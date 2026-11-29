"""Guards for local worker entrypoints. An audit hook covers Python networking."""
import sys


def offline():
    def reject_network(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
                     "socket.gethostbyaddr", "socket.getnameinfo", "socket.sendto"}:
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
