import logging
from flask import Flask
from config import Config
from app.extensions import db, login_manager, migrate
from app.middleware.logging_middleware import configure_logging, init_request_logging
from app.utils.decimal_math import DecimalJSONProvider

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
    app_obj.json = DecimalJSONProvider(app_obj)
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
    from app.routes.intelligence import intelligence_bp
    from app.routes.procurement import procurement_bp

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
    app_obj.register_blueprint(intelligence_bp)
    app_obj.register_blueprint(procurement_bp)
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
        import sys
        import app.models  # Ensure all SQLAlchemy models are registered
        import app.brain.models  # Ensure BrainQueryLog is registered in metadata

        is_alembic_cmd = (
            os.environ.get('SARTHI_MIGRATION_RUN') == '1'
            or (len(sys.argv) >= 2 and sys.argv[1] == 'db')
            or ('alembic' in os.path.basename(sys.argv[0]).lower())
        )
        skip_auto = app_obj.config.get('SKIP_AUTO_CREATE_ALL', False) or is_alembic_cmd
        db_uri = str(app_obj.config.get('SQLALCHEMY_DATABASE_URI') or '')

        if not skip_auto:
            if app_obj.config.get('TESTING') or db_uri.startswith('sqlite'):
                db.create_all()
            else:
                # Non-SQLite databases must never silently fall back to local SQLite on failure
                with db.engine.connect():
                    pass

        if not skip_auto and not app_obj.config.get('TESTING') and app_obj.config.get('SEED_DEMO', True):
            try:
                from app.utils.db_locks import LOCK_BOOT_SEED, pg_advisory_lock
                from app.models import Product
                with pg_advisory_lock(LOCK_BOOT_SEED) as acquired:
                    if acquired and Product.query.count() == 0:
                        logger.info("First boot detected: auto-loading demo seed inventory")
                        from seed.load_seed import run_seed_in_context
                        run_seed_in_context()
            except Exception as e:
                logger.warning("Database init notice: %s", e)

    from app.cli import register_cli
    register_cli(app_obj)

    from app.middleware.tenant_auth import init_tenant_context_hooks
    init_tenant_context_hooks(app_obj)

    return app_obj
