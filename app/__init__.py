import logging
from flask import Flask
from config import Config
from app.extensions import db, login_manager, migrate
from app.middleware.logging_middleware import configure_logging, init_request_logging

logger = logging.getLogger(__name__)


def validate_production_config(app_obj: Flask) -> None:
    """Fail fast in production if DATABASE_URL or SECRET_KEY are missing/unsafe."""
    import os
    flask_env = app_obj.config.get('FLASK_ENV') or os.environ.get('FLASK_ENV', 'development')
    if flask_env != 'production' or app_obj.config.get('TESTING'):
        return

    db_uri = str(app_obj.config.get('SQLALCHEMY_DATABASE_URI') or '')
    if not db_uri or db_uri.startswith('sqlite'):
        raise RuntimeError(
            "Production startup blocked: FLASK_ENV=production requires a non-SQLite DATABASE_URL."
        )

    secret_key = str(app_obj.config.get('SECRET_KEY') or '')
    if not secret_key or secret_key == 'dev-secret-key-change-in-production' or len(secret_key) < 32:
        raise RuntimeError(
            "Production startup blocked: FLASK_ENV=production requires a strong SECRET_KEY (>= 32 chars)."
        )

    if not app_obj.config.get('SESSION_COOKIE_SECURE'):
        app_obj.config['SESSION_COOKIE_SECURE'] = True

    engine_opts = dict(app_obj.config.get('SQLALCHEMY_ENGINE_OPTIONS') or {})
    engine_opts.setdefault('pool_pre_ping', True)
    app_obj.config['SQLALCHEMY_ENGINE_OPTIONS'] = engine_opts

    if app_obj.config.get('SEED_DEMO'):
        logger.warning("SEED_DEMO=true in production; disable after initial deployment.")


def create_app(config_class=Config):
    import os
    root_dir = os.path.dirname(os.path.dirname(__file__))
    root_static = os.path.join(root_dir, 'static')
    app_obj = Flask(__name__, static_folder=root_static, static_url_path='/static')
    if isinstance(config_class, dict):
        app_obj.config.from_object(Config)
        app_obj.config.update(config_class)
    elif config_class:
        app_obj.config.from_object(config_class)

    validate_production_config(app_obj)
    configure_logging(app_obj)
    init_request_logging(app_obj)

    # Initialize extensions
    db.init_app(app_obj)
    login_manager.init_app(app_obj)
    migrate.init_app(app_obj, db)

    # Optional Production Sentry Exception Monitoring
    sentry_dsn = os.environ.get('SENTRY_DSN')
    if sentry_dsn and not sentry_dsn.startswith('mock'):
        try:
            import sentry_sdk
            from sentry_sdk.integrations.flask import FlaskIntegration
            sentry_sdk.init(
                dsn=sentry_dsn,
                integrations=[FlaskIntegration()],
                traces_sample_rate=0.2,
                send_default_pii=False,
                environment=os.environ.get('FLASK_ENV', 'development'),
                release=os.environ.get('APP_RELEASE', 'dev'),
            )
        except Exception as sentry_err:
            logger.warning("Sentry init notice: %s", sentry_err)

    # Register blueprints
    from app.routes.main import main_bp
    from app.routes.health import health_bp
    from app.routes.auth import auth_bp
    from app.routes.products import products_bp
    from app.routes.inventory import inventory_bp
    from app.routes.customers import customers_bp
    from app.routes.payments import payments_bp
    from app.routes.billing import billing_bp
    from app.routes.receipts import receipts_bp
    from app.routes.sales import sales_bp
    from app.routes.voice import voice_bp
    from app.routes.ai import ai_bp
    from app.routes.assistant import assistant_bp
    from app.routes.alerts import alerts_bp
    from app.routes.inventory_csv import inventory_csv_bp
    from app.routes.stores import stores_bp
    from app.routes.chat import chat_bp

    app_obj.register_blueprint(main_bp)
    app_obj.register_blueprint(health_bp)
    app_obj.register_blueprint(auth_bp)
    app_obj.register_blueprint(products_bp)
    app_obj.register_blueprint(inventory_bp)
    app_obj.register_blueprint(customers_bp)
    app_obj.register_blueprint(payments_bp)
    app_obj.register_blueprint(billing_bp)
    app_obj.register_blueprint(receipts_bp)
    app_obj.register_blueprint(sales_bp)
    app_obj.register_blueprint(voice_bp)
    app_obj.register_blueprint(ai_bp)
    app_obj.register_blueprint(assistant_bp)
    app_obj.register_blueprint(alerts_bp)
    app_obj.register_blueprint(inventory_csv_bp)
    app_obj.register_blueprint(stores_bp)
    app_obj.register_blueprint(chat_bp)
    from app.brain.routes import brain_bp; app_obj.register_blueprint(brain_bp)

    # Global 413 & 500 Error Handlers (Sanitized output)
    @app_obj.errorhandler(413)
    def handle_payload_too_large(e):
        return {
            "error": {
                "code": "PAYLOAD_TOO_LARGE",
                "message": "Request payload exceeds the maximum allowed 5 MB size."
            }
        }, 413

    @app_obj.errorhandler(500)
    def handle_internal_server_error(e):
        return {
            "error": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "An internal server error occurred. Please try again."
            }
        }, 500

    # Automatically ensure DB tables & seed demo inventory on boot
    with app_obj.app_context():
        import app.models  # Ensure all SQLAlchemy models are registered
        
        def _sync_sqlite_schema():
            try:
                if 'sqlite' in str(db.engine.url):
                    import sqlite3
                    raw_uri = str(db.engine.url).replace('sqlite:///', '')
                    db_path = raw_uri.replace('/', os.sep)
                    if os.path.exists(db_path):
                        conn = sqlite3.connect(db_path)
                        cur = conn.cursor()
                        
                        # 1. Stores table columns
                        cur.execute("PRAGMA table_info(stores);")
                        existing_cols = [c[1] for c in cur.fetchall()]
                        if existing_cols:
                            if 'phone' not in existing_cols:
                                cur.execute("ALTER TABLE stores ADD COLUMN phone VARCHAR(20);")
                            if 'gstin' not in existing_cols:
                                cur.execute("ALTER TABLE stores ADD COLUMN gstin VARCHAR(20);")
                            if 'is_active' not in existing_cols:
                                cur.execute("ALTER TABLE stores ADD COLUMN is_active BOOLEAN DEFAULT 1;")

                        # 2. Product_synonyms table columns
                        cur.execute("PRAGMA table_info(product_synonyms);")
                        syn_cols = [c[1] for c in cur.fetchall()]
                        if syn_cols:
                            if 'evidence_count' not in syn_cols:
                                cur.execute("ALTER TABLE product_synonyms ADD COLUMN evidence_count INTEGER DEFAULT 1;")
                            if 'last_confirmed_at' not in syn_cols:
                                cur.execute("ALTER TABLE product_synonyms ADD COLUMN last_confirmed_at DATETIME;")
                            if 'is_auto_learned' not in syn_cols:
                                cur.execute("ALTER TABLE product_synonyms ADD COLUMN is_auto_learned BOOLEAN DEFAULT 0;")

                        conn.commit()
                        conn.close()
            except Exception:
                pass

        db_uri = str(app_obj.config.get('SQLALCHEMY_DATABASE_URI') or '')
        if app_obj.config.get('TESTING') or db_uri.startswith('sqlite'):
            _sync_sqlite_schema()
            db.create_all()
        else:
            # Non-SQLite databases must never silently fall back to local SQLite on failure
            with db.engine.connect():
                pass

        if not app_obj.config.get('TESTING') and app_obj.config.get('SEED_DEMO', True):
            try:
                from app.models import Product
                if Product.query.count() == 0:
                    logger.info("First boot detected: auto-loading demo seed inventory")
                    from seed.load_seed import run_seed_in_context
                    run_seed_in_context()
            except Exception as e:
                logger.warning("Database init notice: %s", e)

    return app_obj
