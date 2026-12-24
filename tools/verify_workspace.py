"""Verify workspace capabilities with disposable fixtures and no downloads."""

import argparse
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

# Use the same local Node and browser installation as Swarm workers.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.dont_write_bytecode = True
from worker_tools import environment


class CheckError(Exception):
    pass


class ExamplePage(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/":
            self.send_error(404)
            return
        page = b"<!doctype html><title>Workspace verification</title>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, *_args):
        pass


BROWSER_CHECK = """
(async () => {
    let stage = 'Playwright (módulo Node playwright)';
    try {
        const { chromium } = require('playwright');
        stage = 'Chromium headless (binario o dependencias de ejecución)';
        const browser = await chromium.launch({ timeout: 10000 });
        try {
            stage = 'Chromium (creación de página)';
            const page = await browser.newPage();
            const url = process.argv[1];
            await page.route('**/*', route =>
                route.request().url() === url ? route.continue() : route.abort());
            stage = 'Conexión local a ' + url;
            const response = await page.goto(url, { timeout: 5000 });
            if (!response || response.status() !== 200) {
                throw new Error('HTTP ' + (response ? response.status() : 'sin respuesta'));
            }
            stage = 'Página local';
            if (await page.title() !== 'Workspace verification') {
                throw new Error('título inesperado');
            }
        } finally {
            await browser.close();
        }
        console.log('OK');
    } catch (error) {
        console.error(stage + ': ' + error.message.split('\\n')[0]);
        process.exitCode = 1;
    }
})();
"""


def run_check(label, command, workspace, env, timeout=10):
    try:
        result = subprocess.run(
            command, check=False, cwd=workspace, env=env, capture_output=True,
            text=True, errors="replace", timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise CheckError(f"{label}: ejecutable ausente ({command[0]})") from exc
    except subprocess.TimeoutExpired as exc:
        raise CheckError(f"{label}: tiempo límite de {timeout} s agotado") from exc
    except OSError as exc:
        raise CheckError(f"{label}: {exc}") from exc
    if result.returncode:
        detail = next(iter(result.stderr.strip().splitlines()), "sin diagnóstico")
        raise CheckError(f"{label}: código {result.returncode}, {detail}")
    if result.stdout.strip() != "OK":
        raise CheckError(f"{label}: salida inesperada")


def verify_files(workspace):
    source = workspace / "original.txt"
    renamed = workspace / "renamed.txt"
    nested = workspace / "subfolder" / "nested.txt"
    stage = "crear archivo"
    try:
        with source.open("x", encoding="utf-8") as fixture:
            fixture.write("original")
        if source.read_text(encoding="utf-8") != "original":
            raise CheckError(f"{stage}: contenido inesperado")
        stage = "editar archivo"
        source.write_text("edited", encoding="utf-8")
        if source.read_text(encoding="utf-8") != "edited":
            raise CheckError(f"{stage}: contenido inesperado")
        stage = "renombrar archivo"
        source.rename(renamed)
        if source.exists() or renamed.read_text(encoding="utf-8") != "edited":
            raise CheckError(f"{stage}: estado inesperado")
        stage = "escribir en subcarpeta"
        nested.parent.mkdir()
        nested.write_text("nested", encoding="utf-8")
        if nested.read_text(encoding="utf-8") != "nested":
            raise CheckError(f"{stage}: contenido inesperado")
        stage = "borrar archivos"
        renamed.unlink()
        nested.unlink()
        if renamed.exists() or nested.exists():
            raise CheckError(f"{stage}: el archivo sigue presente")
    except OSError as exc:
        raise CheckError(f"{stage}: {exc}") from exc


def verify_browser(workspace, env):
    try:
        server = HTTPServer(("127.0.0.1", 0), ExamplePage)
    except OSError as exc:
        raise CheckError(f"Conexión local: escucha en 127.0.0.1 fallida ({exc})") from exc
    with server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/"
            run_check("Navegador", ["node", "-e", BROWSER_CHECK, url], workspace, env, timeout=25)
        finally:
            server.shutdown()
            thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="verificar Chromium en loopback")
    args = parser.parse_args()
    project = Path.cwd()
    env = environment(project)
    try:
        with TemporaryDirectory(prefix=".verify-workspace-", dir=project) as directory:
            workspace = Path(directory)
            verify_files(workspace)
            print("OK archivos y subcarpetas")
            run_check("Python", [sys.executable, "-I", "-c", "print('OK')"], workspace, env)
            print("OK Python")
            run_check("Node", ["node", "-e", "console.log('OK')"], workspace, env)
            print("OK Node")
            if args.browser:
                verify_browser(workspace, env)
                print("OK Playwright, Chromium headless y conexión local")
    except (CheckError, OSError) as exc:
        print(f"FALLO {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
