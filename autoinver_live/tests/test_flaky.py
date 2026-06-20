from flask import Flask, jsonify

testapp = Flask(__name__)

@testapp.route("/ping")
def ping():
    return jsonify({"ok": True})

print("Rutas:", [r.rule for r in testapp.url_map.iter_rules()])
testapp.run(host="127.0.0.1", port=5001)