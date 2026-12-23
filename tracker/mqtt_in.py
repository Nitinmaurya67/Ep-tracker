"""Optional: receive gateway messages through an MQTT broker instead of straight over HTTP."""


def start(app, host, port, topic, user=None, password=None, tls=False):
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        raise SystemExit("MQTT needs one extra package. Run:  python -m pip install paho-mqtt")
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "staff-tracker")
    if user:
        c.username_pw_set(user, password)
    if tls:
        c.tls_set()

    def on_connect(client, userdata, flags, reason_code, properties):
        app.mqtt_status = f"Broker refused: {reason_code}" if reason_code.is_failure else "connected"
        if not reason_code.is_failure:
            client.subscribe(topic)

    def on_disconnect(client, userdata, flags, reason_code, properties):
        app.mqtt_status = "Not connected to the MQTT broker"

    def on_message(client, userdata, msg):
        try:
            app.intake(msg.topic.rstrip("/").rsplit("/", 1)[-1], msg.payload)    # topic ends with the gateway MAC
        except Exception as e:
            print("MQTT message skipped:", e)

    c.on_connect, c.on_disconnect, c.on_message = on_connect, on_disconnect, on_message
    app.mqtt_status = "Not connected to the MQTT broker"
    c.connect_async(host, port)
    c.loop_start()
    return c
