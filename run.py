import sys
import socket
import argparse
import subprocess
import threading

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

from app import create_app

app = create_app()

def get_local_ip():
    """Detect local LAN/Wi-Fi IPv4 address."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = '127.0.0.1'
    finally:
        s.close()
    return ip

def print_qr(url):
    """Print an ASCII QR Code directly in the terminal for phone cameras."""
    try:
        import qrcode
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8')
        qr = qrcode.QRCode(box_size=1, border=1)
        qr.add_data(url)
        qr.print_ascii(invert=True)
    except Exception:
        pass

def start_tunnel(port=5000):
    """Start an automatic background HTTPS tunnel (localtunnel) for mobile mic access."""
    def _run():
        try:
            import urllib.request
            try:
                pub_ip = urllib.request.urlopen('https://loca.lt/mytunnelpassword', timeout=4).read().decode('utf-8').strip()
            except Exception:
                pub_ip = 'Check your public IP'

            cmd = ['cmd.exe', '/c', f'npx --yes localtunnel --port {port}']
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in iter(p.stdout.readline, ''):
                if 'your url is:' in line:
                    tunnel_url = line.split('your url is:')[-1].strip()
                    print("\n" + "="*56)
                    print("  🌐 SECURE HTTPS PHONE LINK (VOICE / MIC READY)")
                    print("="*56)
                    print(f"  👉 Open URL on Phone: {tunnel_url}")
                    print(f"  🔑 Tunnel Password:   {pub_ip}")
                    print("="*56)
                    print("  Scan this QR Code on your phone to open:")
                    print_qr(tunnel_url)
                    print("="*56 + "\n")
                    break
        except Exception as e:
            print(f"Tunnel notice: {e}")

    t = threading.Thread(target=_run, daemon=True)
    t.start()

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Vyapar Saarthi Server")
    parser.add_argument('--port', type=int, default=5000, help='Port to run on (default 5000)')
    parser.add_argument('--tunnel', action='store_true', help='Start secure HTTPS tunnel for mobile microphone access')
    parser.add_argument('--ssl', action='store_true', help='Serve using self-signed adhoc SSL')
    args = parser.parse_args()

    port = args.port
    local_ip = get_local_ip()
    protocol = "https" if args.ssl else "http"
    local_url = f"{protocol}://{local_ip}:{port}"
    pc_url = f"{protocol}://localhost:{port}"

    print("\n" + "="*56)
    print("  🚀 VYAPAR SAARTHI - SERVER STARTED")
    print("="*56)
    print(f"  🖥️  PC Browser:      {pc_url}")
    print(f"  📱 Phone (Wi-Fi):    {local_url}")
    print("="*56)
    print("  Scan this QR Code with your phone camera to open:")
    print_qr(local_url)
    print("="*56)
    if not args.tunnel:
        print("  💡 Tip: To enable mobile microphone with HTTPS, run:")
        print("     python run.py --tunnel")
        print("="*56 + "\n")

    if args.tunnel:
        print("  ⏳ Establishing secure HTTPS tunnel for mobile phone...")
        start_tunnel(port)

    ssl_ctx = 'adhoc' if args.ssl else None
    app.run(host='0.0.0.0', port=port, debug=app.config.get('DEBUG', False), ssl_context=ssl_ctx)
