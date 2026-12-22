import argparse
from pathlib import Path
from .api import create_app
from .demo import local


def main():
    parser = argparse.ArgumentParser(description="Абонемент")
    parser.add_argument("command",choices=["demo","check"])
    args=parser.parse_args()
    if args.command=="check":
        import unittest
        suite=unittest.defaultTestLoader.discover("tests")
        if suite.countTestCases()==0:
            raise SystemExit("Тесты не найдены. Проверьте каталог запуска.")
        raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
    import uvicorn
    app=create_app(local())
    print("Откройте http://127.0.0.1:8000")
    print("Пароли и локальный код администратора (factor):",Path("state/demo-credentials.json").resolve())
    uvicorn.run(app,host="127.0.0.1",port=8000,proxy_headers=False, access_log=False)


if __name__=="__main__":
    main()
