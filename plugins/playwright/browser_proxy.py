"""
Function: Run a local SOCKS5 proxy between the browser and the server named
          in each URL, validating destination IP addresses before connecting
          to protect the Omega host system and private network from potentially
          malicious websites.

Inputs:  SOCKS5 CONNECT requests containing a hostname or IP address and a TCP port.

Outputs: A SOCKS5 success reply and a bidirectional TCP tunnel, or a failure reply
         if the destination is blocked or unreachable.

Remarks: SOCKS5 lets a browser ask a proxy to open a TCP connection on its
         behalf. We chose it because Playwright supports it directly and it
         lets Omega check each destination before connecting without having
         to decrypt HTTPS traffic.

         playwright_bridge.py starts this SOCKS5 proxy in a background thread.
         The browser sends requests directly to the proxy in browser_proxy.py,
         which validates each destination, connects to it and relays traffic
         in both directions.

         A hostname can resolve to a public IP during URL validation and a private
         IP when the browser connects. To prevent a DNS rebinding attack, the
         proxy checks every resolved address at connection time, rejects the
         whole request if any address is disallowed, and connects directly to
         a validated IP without another DNS lookup.
"""

import ipaddress
import select
import socket
import socketserver
import threading


def public_endpoints(host, port):
    """Resolve the host and reject all results if any address is disallowed."""
    if not host or "%" in host or "\x00" in host:
        raise ValueError("invalid or scoped hostname")
    endpoints = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not endpoints:
        raise ValueError("hostname did not resolve")
    for family, _, _, _, address in endpoints:
        ip = ipaddress.ip_address(address[0])
        if family == socket.AF_INET6:
            # Avoid IPv6 transition addresses that can hide an IPv4 destination.
            if (ip.ipv4_mapped or ip.sixtofour or ip.teredo or
                    ip in ipaddress.ip_network("64:ff9b::/96") or address[3]):
                raise ValueError("translated or scoped addresses are not allowed")
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or
                (ip.version == 6 and ip.is_site_local)):
            raise ValueError("local and private network addresses are not allowed")
    return endpoints


def _read(stream, size):
    """Read exactly size bytes, even when a SOCKS5 field arrives in fragments."""
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            raise EOFError
        data.extend(chunk)
    return bytes(data)


def _destination(stream):
    """Decode the destination host and port from a SOCKS5 TCP CONNECT request."""
    version, command, reserved, kind = _read(stream, 4)
    # Require SOCKS version 5, command 1 (TCP CONNECT) and a zero reserved byte.
    if (version, command, reserved) != (5, 1, 0):
        raise ValueError("only SOCKS5 TCP CONNECT is supported")
    # Address type 3 carries a length-prefixed hostname. Types 1 and 4 carry IPv4 and IPv6.
    if kind == 3:
        host = _read(stream, _read(stream, 1)[0]).decode("ascii")
    elif kind in (1, 4):
        host = str(ipaddress.ip_address(_read(stream, 4 if kind == 1 else 16)))
    else:
        raise ValueError("invalid address type")
    port = int.from_bytes(_read(stream, 2), "big")
    if not port:
        raise ValueError("invalid destination port")
    return host, port


def _relay(client, peer):
    """Forward bytes in both directions, allowing either side to finish sending first."""
    readers = [client, peer]
    while readers:
        # Five minutes of inactivity ends this tunnel and leaves the proxy running.
        ready, _, _ = select.select(readers, [], [], 300)
        if not ready:
            return
        for source in ready:
            target = peer if source is client else client
            data = source.recv(65536)
            if data:
                target.sendall(data)
            else:
                readers.remove(source)
                target.shutdown(socket.SHUT_WR)


class _Tunnel(socketserver.StreamRequestHandler):
    """Handle the SOCKS5 handshake and TCP relay for one browser connection."""

    # Never buffer browser payload bytes while reading the handshake.
    rbufsize = 0
    # Allow up to 15 seconds per browser socket operation.
    timeout = 15

    def handle(self):
        """Negotiate SOCKS5 with the browser and relay traffic if the connection succeeds."""
        try:
            version, count = _read(self.rfile, 2)
            if version != 5 or 0 not in _read(self.rfile, count):
                # 0xFF tells the browser that no offered authentication method is supported.
                self.wfile.write(b"\x05\xff")
                return
            # Select method 0x00 (no authentication required).
            self.wfile.write(b"\x05\x00")
            try:
                peer = self.server.connect(*_destination(self.rfile))
            except (ValueError, OSError):
                # Report all rejected or failed connections as denied by policy (0x02).
                self.wfile.write(b"\x05\x02\x00\x01" + bytes(6))
                return
            try:
                # Report CONNECT success (0x00) before forwarding any traffic.
                self.wfile.write(b"\x05\x00\x00\x01" + bytes(6))
                _relay(self.request, peer)
            finally:
                self.server.release(peer)
        except (EOFError, OSError, ValueError):
            # Client disconnected, timed out, or the session was closed.
            return


class BrowserProxy(socketserver.ThreadingTCPServer):
    """Manage the listener, worker threads and sockets for one browser session."""

    daemon_threads = True
    request_queue_size = 64

    def __init__(self):
        """Start the proxy on an available loopback port and expose its URL to Playwright."""
        self._lock = threading.Lock()
        self._sockets = set()
        self._closed = False
        super().__init__(("127.0.0.1", 0), _Tunnel)
        self.url = f"socks5://127.0.0.1:{self.server_address[1]}"
        self._thread = threading.Thread(target=self.serve_forever, args=(0.1,), daemon=True)
        try:
            self._thread.start()
        except Exception:
            self.server_close()
            raise

    def process_request(self, request, client_address):
        """Check the socket limit and track each accepted client before starting its worker."""
        with self._lock:
            # Refuse new clients at 256 tracked sockets, counting both ends of each tunnel.
            if self._closed or len(self._sockets) >= 256:
                request.close()
                return
            self._sockets.add(request)
        try:
            super().process_request(request, client_address)
        except Exception:
            self.release(request)
            raise

    def shutdown_request(self, request):
        """Release the browser connection when its request handler finishes."""
        self.release(request)

    def release(self, sock):
        """Remove a client or destination socket from session tracking and close it."""
        with self._lock:
            self._sockets.discard(sock)
        sock.close()

    def connect(self, host, port):
        """Try validated IP addresses in order and return the first connected socket."""
        for family, kind, proto, _, address in public_endpoints(host, port):
            with self._lock:
                if self._closed:
                    raise OSError("browser proxy closed")
                peer = socket.socket(family, kind, proto)
                self._sockets.add(peer)
            try:
                # Limit the connection attempt and each subsequent socket operation to 15 seconds.
                peer.settimeout(15)
                # Use the exact sockaddr from getaddrinfo, never the original name.
                peer.connect(address)
                return peer
            except OSError:
                self.release(peer)
        raise OSError("no reachable public address")

    def close(self):
        """Stop the listener and close all client and destination sockets for this session."""
        with self._lock:
            self._closed = True
            active = list(self._sockets)
        self.shutdown()
        self.server_close()
        self._thread.join()
        for sock in active:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.release(sock)
