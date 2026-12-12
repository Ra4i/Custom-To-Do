"""Стартира сайта: python run.py"""
import os

from waitress import serve

from app import create_app, ensure_admin_code

app = create_app()

if __name__ == "__main__":
    with app.app_context():
        code = ensure_admin_code()
    if code:
        print(f"\n  Код за регистрация на администратор: {code}\n")
    port = int(os.environ.get("PORT", 5000))
    print(f"Сайтът работи на http://localhost:{port}")
    # 0.0.0.0 позволява достъп и от телефон в същата Wi-Fi мрежа.
    serve(app, host="0.0.0.0", port=port)
