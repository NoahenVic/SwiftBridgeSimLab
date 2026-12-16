"""Verify the Quick Tunnel to this process before sharing its address.
The optional backup uses SSH with a pinned host key and TLS to the agent.
Only the session key authenticates the public route metadata.
"""
import base64
import hashlib
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager, ExitStack


# https://pinggy.io/ publishes the SHA256 fingerprint in its host key FAQ.
# Only this key can authenticate the SSH service. Never consult ~/.ssh.
KNOWN_HOST = (
    "[free.pinggy.io]:443 ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAACAQDF0YJigZJU62vn4rsKGRjIRTtMe/suc3d"
    "4YDe0iIvFzLMuaN78oxhWn9Uqefe1gN++dYVssspsgsvTXTTBcxxo3WoFeNr1z/+osJ45+Yxoa0pbaJdAwbr8CqjDa96"
    "r9/AhAXHoKncAByEOSiXfdWCXf84YC+Hu48/gZOqSZ3VqPz+nNGFByJcqYJ+jSELSqCNWVLWFxx7vH270Kymw2XkdOW4"
    "7zzDNO7X4uByxHfaZMgI6phoaNglGizM0VNMQPL5GbspVGejFQE85QJbX3oF8vuCYnM+OMkwopHG+muh6Tro8+fm6G/f"
    "cmu34YJNbU3oaTdW1YPqvcKFX1AuIY9CA5lLZR9A1rOJ+fd4JEYaoTxwUN2ZPcrf7JEnvHmcV9hmupTSllJzLk4smDpl"
    "5PSknDm68/h/z/ZmaDlunGsHnn397fwCwS7sO9Q1yIuZ+Bri0td7+N2EK1mvM/qsnrSauOymcmqYVy6TLiejHdoVl8+l"
    "KqatkTxyFf/3MP8ylCKSoP0SJZratcU1n+0EciG+IjEzdPZ/1tuJZhBWqOUbYfUl+WgovH+J+AQKtoNzPP+fLtLNcmLE"
    "hx99N2y5l7A8IOlyy41Minq4N7V5X8Q7QHhEoocatNNn5JRYe/25P9aQelF0ItMD0PEmf8rIHWMqbwnwQ8pVVdDhE6mw"
    "hDskBIw=="
)
HOST = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.(?:run\.pinggy-free|a\.pinggy|a\.free\.pinggy)\.link"


def endpoint(banner):
    # The SSH banner also mentions marketing URLs. Only take the TLS route.
    banner = re.sub(r"\x1b\[[0-9;]*m", "", banner)
    match = re.search(r"(?:^|\s)tls://(" + HOST + r")(?::443)?/?(?:\s|$)", banner)
    return match[1] if match else None


def identity(folder):
    known = folder / "known_hosts"
    known.write_text(KNOWN_HOST + "\n", encoding="ascii")
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "swiftbridge",
                    "-f", str(folder / "id")], check=True, timeout=5, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ssh_command(folder, port):
    return ["ssh", "-F", "none", "-T", "-p", "443", "-o", "BatchMode=yes",
            "-o", "IdentityAgent=none", "-o", "IdentitiesOnly=yes", "-i", str(folder / "id"),
            "-o", "PreferredAuthentications=publickey", "-o", "StrictHostKeyChecking=yes",
            "-o", "GlobalKnownHostsFile=none", "-o", 'UserKnownHostsFile="' + (folder / "known_hosts").as_posix() + '"',
            "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=7",
            "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=3",
            "-R", f"0:127.0.0.1:{port}", "tls@free.pinggy.io"]


def certificate(folder, host):
    """One self-signed end certificate with an exact DNS SAN, no machine trust changes."""
    if not re.fullmatch(HOST, host):
        raise ValueError("unexpected tunnel name")
    config = folder / "cert.conf"
    config.write_text("[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=ext\n"
                      "[dn]\nCN=SwiftBridge\n[ext]\nbasicConstraints=critical,CA:FALSE\n"
                      "keyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n"
                      f"subjectAltName=DNS:{host}\n", encoding="ascii")
    subprocess.run(["openssl", "req", "-new", "-x509", "-nodes", "-newkey", "rsa:2048",
                    "-sha256", "-days", "1", "-config", str(config),
                    "-keyout", str(folder / "agent.key"), "-out", str(folder / "agent.pem")],
                   check=True, timeout=8, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


class SecureServer(ThreadingHTTPServer):
    """Negotiate TLS in the request thread so a slow peer cannot block input."""
    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(8)
            with self.context.wrap_socket(request, server_side=True) as secure:
                secure.settimeout(60)
                super().process_request_thread(secure, client_address)
        except OSError:
            request.close()

    def handle_error(self, request, client_address):
        # A viewer can drop a keep-alive socket between requests.
        if not isinstance(sys.exc_info()[1], (ConnectionAbortedError, ConnectionResetError,
                                               BrokenPipeError, ssl.SSLEOFError)):
            super().handle_error(request, client_address)


def tls_context(folder):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(folder / "agent.pem", folder / "agent.key")
    return context


class Probe(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(self.server.challenge)))
        self.end_headers()
        self.wfile.write(self.server.challenge)


def verify(host, challenge, context=None):
    """Match a fresh random response. Never send the bearer token to a probe."""
    # A connector can print its URL before the hostname or the edge is ready.
    until = time.monotonic() + 13
    for delay in (0, 1, 2, 4):
        if delay:
            if time.monotonic() + delay >= until:
                break
            time.sleep(delay)
        client = http.client.HTTPSConnection(host, timeout=3, context=context)
        try:
            client.connect()
            ip = client.sock.getpeername()[0]
            if not ipaddress.ip_address(ip).is_global:
                reason = "non-public destination"
                break
            client.request("GET", "/probe/" + secrets.token_hex(8))
            reply = client.getresponse()
            if reply.status == 200:
                if hmac.compare_digest(reply.read(64), challenge):
                    return ip
                reason = "wrong session response"
                break
            reason = f"HTTP {reply.status}"
            if reply.status < 500:
                break
        except socket.gaierror:
            reason = "DNS lookup failed"
        except ssl.SSLCertVerificationError:
            reason = "TLS certificate rejected"
            break
        except ssl.SSLError:
            reason = "TLS negotiation failed"
        except TimeoutError:
            reason = "request timed out"
        except (OSError, http.client.HTTPException):
            reason = "connection failed"
        finally:
            client.close()
    print(f"Tunnel check failed ({reason}).", flush=True)
    return None


def signed_route(host, ip, cert, token):
    message = f"SwiftBridge route v1\n{host}\n{ip}\n{cert}".encode("ascii")
    mac = hmac.new(token.encode(), message, hashlib.sha256).digest()
    return dict(url="https://" + host, ip=ip, cert=cert, proof=base64.b64encode(mac).decode("ascii"))


class NoAddress(RuntimeError):
    """The provider did not return a usable address."""


@contextmanager
def connector(args, folder, pattern):
    # No repository credentials, session secret, user SSH agent or key files.
    with (folder / "connector.log").open("w+b") as output:
        child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=output,
                                 stderr=subprocess.STDOUT, cwd=folder,
                                 env={"PATH": os.environ["PATH"], "HOME": str(folder)})
        try:
            until = time.monotonic() + 15
            host = None
            while child.poll() is None and time.monotonic() < until:
                banner = (folder / "connector.log").read_text(errors="replace")
                found = pattern(banner)
                if found:
                    host = found
                    break
                time.sleep(.15)
            if not host:
                raise NoAddress()
            yield host
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def activate(server, handler, root, token, host, pem=None, start_session=None):
    """Probe the exact listener that will handle video and input."""
    server.challenge = secrets.token_bytes(32)
    thread = threading.Thread(target=server.serve_forever, args=(.1,), daemon=True)
    thread.start()
    try:
        context = ssl.create_default_context(cafile=str(pem)) if pem else None
        ip = verify(host, server.challenge, context)
        if not ip:
            return False
        cert = ""
        if pem:
            cert = base64.b64encode(ssl.PEM_cert_to_DER_cert(pem.read_text())).decode("ascii")
        if start_session:
            start_session()
        server.RequestHandlerClass = handler
        (root / "route.json").write_text(json.dumps(signed_route(host, ip, cert, token)))
        print("Verified Pinggy TLS." if pem else "Verified Cloudflare HTTPS.", flush=True)
        print("agent listening on the verified tunnel", flush=True)
        thread.join()
        return True
    finally:
        server.shutdown()
        thread.join()


def quick_host(text):
    found = re.search(r"(?:^|\s)https://(?!api\.)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.trycloudflare\.com)(?:\s|$)", text)
    return found[1] if found else None


def fresh_route(stack, root, provider):
    # A failed connector may still forward traffic to the original port.
    # Give each new attempt its own listener, files and challenge.
    folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="sb-tls-", dir=root)))
    if provider == "Cloudflare":
        server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Probe))
        args = ["cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{server.server_port}"]
        return server, stack.enter_context(connector(args, folder, quick_host)), None

    identity(folder)
    server = stack.enter_context(SecureServer(("127.0.0.1", 0), Probe, bind_and_activate=False))
    server.server_bind()
    host = stack.enter_context(connector(ssh_command(folder, server.server_port), folder, endpoint))
    certificate(folder, host)
    server.context = tls_context(folder)
    server.server_activate()
    return server, host, folder / "agent.pem"


def serve(handler, token, port, root, allow_pinggy, start_session=None):
    url = root / "tunnel.url"
    host = quick_host(url.read_text().strip()) if url.is_file() else None
    if host:
        print("Checking the initial Cloudflare tunnel.", flush=True)
        with ThreadingHTTPServer(("127.0.0.1", port), Probe) as server:
            if activate(server, handler, root, token, host, start_session=start_session):
                return

    # Opting into the backup must not disable Cloudflare recovery. Only
    # retry setup, never a session that already accepted a verified route.
    providers = ("Pinggy", "Cloudflare", "Pinggy") if allow_pinggy else ("Cloudflare",)
    for provider in providers:
        print(f"Opening a fresh {provider} tunnel.", flush=True)
        with ExitStack() as stack:
            try:
                server, host, pem = fresh_route(stack, root, provider)
            except NoAddress:
                print(f"{provider} returned no usable address.", flush=True)
                continue
            except (OSError, subprocess.SubprocessError) as error:
                print(f"{provider} setup failed ({type(error).__name__}).", flush=True)
                continue
            if activate(server, handler, root, token, host, pem, start_session):
                return
    raise RuntimeError("no verified simulator tunnel")


if __name__ == "__main__":
    import sim_agent
    try:
        sim_agent.main(lambda handler, token, port, start: serve(
            handler, token, port, Path(os.environ["RUNNER_TEMP"]),
            os.environ.get("ALLOW_PINGGY") == "true", start))
    except Exception as error:
        # Keep the temporary name, credentials and connector output out of Actions.
        print(f"Session setup failed ({type(error).__name__}).", flush=True)
        sys.exit(1)
