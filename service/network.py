"""Constrain the capture browser to public HTTPS, including redirects and subresources."""
import asyncio
import ipaddress
import socket
from contextlib import contextmanager, suppress
from threading import Thread
from urllib.parse import urlsplit, urlunsplit


def public(ip):
    addr = ipaddress.ip_address(ip)
    if getattr(addr, 'ipv4_mapped', None):
        addr = addr.ipv4_mapped
    return addr.is_global and not (addr.is_multicast or addr.is_reserved or addr.is_unspecified)


def normalize(value):
    if not value or len(value) > 2048 or any(ord(c) <= 32 or c == '\\' for c in value):
        raise ValueError('Enter an HTTPS URL without spaces')
    u = urlsplit(value)
    if u.scheme != 'https' or not u.hostname or u.username is not None or u.port not in (443, None):
        raise ValueError('Only public HTTPS URLs on port 443 are supported')
    host = u.hostname.rstrip('.').encode('idna').decode().lower()
    if host.endswith(('.internal', '.local', '.localhost')) or '%' in host or '.' not in host:
        raise ValueError('Use a public hostname')
    if ':' in host:
        raise ValueError('Use a hostname instead of IPv6 literals')
    return urlunsplit(('https', host, u.path or '/', u.query, ''))


async def dial(host):
    addresses = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not public(addr[4][0]) for addr in addresses):
        raise ValueError('Non-public destination')
    # Connect to the checked numeric address. Never do a second hostname lookup.
    for family, _, _, _, addr in sorted(addresses, key=lambda a: a[0] != socket.AF_INET):
        try:
            return await asyncio.wait_for(asyncio.open_connection(addr[0], 443, family=family), 4)
        except (OSError, asyncio.TimeoutError):
            continue
    raise OSError('No reachable address')


@contextmanager
def public_browser(pw):
    """One loopback-only CONNECT proxy per isolated, short-lived capture process."""
    loop = asyncio.new_event_loop()
    budget = 110 * 1024 * 1024

    async def tunnel(reader, writer):
        nonlocal budget
        peer = None
        tasks = []
        try:
            request = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 8)
            method, authority, _ = request.split(b'\r\n', 1)[0].decode('ascii').split()
            if method != 'CONNECT' or not authority.endswith(':443') or budget <= 0:
                raise ValueError('Only TLS tunnels supported')
            host = urlsplit(normalize('https://' + authority)).hostname
            remote, peer = await asyncio.wait_for(dial(host), 10)
            writer.write(b'HTTP/1.1 200 Connection established\r\n\r\n')
            await writer.drain()

            async def pipe(src, dst):
                nonlocal budget
                while budget > 0:
                    packet = await src.read(65536)
                    if not packet:
                        return
                    budget -= len(packet)
                    dst.write(packet)
                    await dst.drain()

            tasks = [asyncio.create_task(pipe(reader, peer)), asyncio.create_task(pipe(remote, writer))]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            if not peer:
                with suppress(OSError):
                    writer.write(b'HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n')
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            writer.close()
            if peer:
                peer.close()

    def serve():
        asyncio.set_event_loop(loop)
        loop.run_forever()
        pending = asyncio.all_tasks(loop)
        for task in pending:
            task.cancel()
        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        loop.close()

    thread = Thread(target=serve, daemon=True)
    thread.start()
    server = asyncio.run_coroutine_threadsafe(asyncio.start_server(tunnel, '127.0.0.1', 0),loop).result(5)
    try:
        port = server.sockets[0].getsockname()[1]
        browser = pw.chromium.launch(proxy={'server':f'http://127.0.0.1:{port}', 'bypass':'<-loopback>'},
            args=['--disable-quic','--force-webrtc-ip-handling-policy=disable_non_proxied_udp',
                  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
        try:
            yield browser
        finally:
            browser.close()
    finally:
        loop.call_soon_threadsafe(server.close)
        loop.call_soon_threadsafe(loop.stop)
        thread.join()
