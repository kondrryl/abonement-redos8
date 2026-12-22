"""Дополнительный тест реального Chromium. Использует временную базу."""
import json
from pathlib import Path
import socket
import tempfile
import threading
import time
import uvicorn
from playwright.sync_api import sync_playwright, expect
from library.api import create_app
from library.demo import local


def test_ui(cfg, creds):
    with sync_playwright() as ctx:
        browser = ctx.chromium.launch(headless=True)
        page = browser.new_page(locale="ru-RU")
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(cfg.public)

        def press(name):
            page.get_by_role("button", name=name, exact=True).first.click()

        def login(login):
            page.locator('[name=login]').fill(login)
            page.locator('[name=password]').fill(creds[login])
            if login == "admin":
                page.locator('[name=factor]').fill(creds["factor"])
            press("Войти")

        def confirm(name):
            page.locator("dialog").get_by_role("button", name=name, exact=True).click()
            expect(page.locator("dialog")).not_to_be_visible()

        login("reader")
        press("Забронировать")
        confirm("Забронировать")
        press("Мои книги")
        expect(page.get_by_text("№ 00125", exact=True)).to_be_visible()
        press("Выйти")
        login("staff")
        press("Выдача и возврат")
        row = page.locator("tr").filter(has_text="00125")
        row.get_by_role("button", name="Выдать").click()
        confirm("Выдать")
        row.get_by_role("button", name="Принять").click()
        confirm("Подтвердить возврат")
        expect(row.get_by_role("button")).to_have_count(0)
        press("Отчёты")
        expect(page.get_by_text("Задолженности", exact=True)).to_be_visible()
        press("Выйти")
        page.set_viewport_size({"width":390, "height":844})
        login("admin")
        press("Журнал событий")
        expect(page.get_by_text("loan.return",exact=True)).to_be_visible()
        press("Резервные копии")
        press("Создать копию")
        confirm("Создать")
        expect(page.get_by_text("Выполнено",exact=True)).to_be_visible()
        assert not errors, errors
        browser.close()
        print("OK: Chromium, читатель, библиотекарь и администратор")


def main():
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        cfg = local(tmp)
        sock.bind(("127.0.0.1",0))
        cfg.public = cfg.staff = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(create_app(cfg),proxy_headers=False,access_log=False))
        worker = threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        worker.start()
        try:
            for _ in range(150):
                if server.started:
                    break
                time.sleep(0.1)
            assert server.started, "Нет локального HTTP-сервера"
            test_ui(cfg, json.loads((Path(tmp)/"demo-credentials.json").read_text("utf-8")))
        finally:
            server.should_exit = True
            worker.join(timeout=8)


if __name__ == "__main__":
    main()
