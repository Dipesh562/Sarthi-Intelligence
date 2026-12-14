import os
from flask import Blueprint, current_app, jsonify, render_template, send_from_directory

from config import Config

main_bp = Blueprint('main', __name__)

@main_bp.route('/', methods=['GET'])
def index():
    return render_template(
        'index.html',
        stt_provider=getattr(Config, 'STT_PROVIDER', 'sarvam'),
        prefer_server_stt=bool(getattr(Config, 'PREFER_SERVER_STT', True)),
    )

@main_bp.route('/manifest.json', methods=['GET'])
def manifest():
    manifest_data = {
        "name": "Vyapar Saarthi - AI Kirana Assistant",
        "short_name": "VyaparSaarthi",
        "description": "Voice-first multilingual business assistant for kirana store owners",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#0ea5e9",
        "icons": [
            {
                "src": "https://cdn-icons-png.flaticon.com/512/3135/3135715.png",
                "sizes": "192x192",
                "type": "image/png"
            },
            {
                "src": "https://cdn-icons-png.flaticon.com/512/3135/3135715.png",
                "sizes": "512x512",
                "type": "image/png"
            }
        ]
    }
    return jsonify(manifest_data)

@main_bp.route('/sw.js', methods=['GET'])
def service_worker():
    static_dir = current_app.static_folder or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'static')
    resp = send_from_directory(static_dir, 'sw.js', mimetype='application/javascript')
    resp.headers['Cache-Control'] = 'no-cache'
    return resp
