import app

app.init("slotwise-demo-2026", True)
with app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler) as server:
    (app.DB.parent / "port").write_text(str(server.server_port), encoding="ascii")
    server.serve_forever()
