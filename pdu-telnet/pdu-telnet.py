from PowerPakPythonAPI import powerPakPython
import paho.mqtt.client as paho
from numpyencoder import NumpyEncoder
from dataclasses import asdict
import prometheus_client
import configparser
import asyncio
import json
import os

from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

FIELD_MAPPINGS = {
    "is_on": "on",
    "current": "current",
    "power": "power",
    "peak_current": "peak_current"
}
# pretend PDU ports are tasmota-flashed plugs too, so they can appear on the tasmota_power schema
# we did the same thing for zigbee plugs
TASMOTA_MAPPINGS = {
    "current": ("Current", float),
    "power": ("Power", int),
}

async def main():
    influxc = InfluxDBClient(
        url = "http://%s:8086" % INFLUXDB_HOST,
        token = os.environ["DOCKER_INFLUXDB_INIT_ADMIN_TOKEN"],
        org = os.environ["DOCKER_INFLUXDB_INIT_ORG"] 
    )
    influxc.ping()

    registry = prometheus_client.CollectorRegistry()
    prom_pdu_power = prometheus_client.Gauge(
        "pdu_power",
        "PDU power loggings",
        labelnames = ["field", "port", "port_name", "host"],
        registry = registry
    )

    mqttc = paho.Client("reg.reaweb.uk/pdu-telnet", clean_session = True)
    mqttc.username_pw_set(os.environ["MQTT_USER"], password = os.environ["MQTT_PASSWD"])
    mqttc.connect(MQTT_HOST, 1883, 60)
    
    pdu_ports = configparser.ConfigParser()
    pdu_ports.read(os.path.join(os.path.dirname(__file__), "pdus.conf"))
    influxdb_points = []

    for pdu_ip, pdu_name in pdu_ports["pdus"].items():
        telnetClient = powerPakPython.telnetClient.TelnetClient(
            host = pdu_ip, 
            username = os.environ["PDU_USER"], 
            password = os.environ["PDU_PASSWD"]
        )
        try:
            pdu_info = asdict(await telnetClient.fetch_device_info())
        except Exception as e:
            print("Could't connect to PDU '%s' (@%s): %s" % (pdu_name, pdu_ip, str(e)))
            continue

        pdu_info["host"] = pdu_ip
        pdu_info["pdu_name"] = pdu_name
        ports = await telnetClient.fetch_outlets()
        for port_num, port in dict(ports).items():
            port_info = asdict(port)
            fields = {FIELD_MAPPINGS[k]: v for k, v in port_info.items() if k in FIELD_MAPPINGS.keys()}
            tasmota_fields = {TASMOTA_MAPPINGS[k][0]: TASMOTA_MAPPINGS[k][1](v) for k, v in fields.items() if k in TASMOTA_MAPPINGS.keys()}
            tags = {**pdu_info, **{"port": int(port_info["outlet_id"]), "port_name": port_info["name"]}}
            print("PDU port '%s.%s' (@%s:%s) has reported: %s" % (pdu_name, port_info["name"], pdu_ip, port_num, json.dumps(fields, cls = NumpyEncoder)))

            mqttc.publish(
                "tele/PDUTelnet/%s/%s/SENSOR" % (pdu_ip, port_num), 
                json.dumps(fields, cls = NumpyEncoder)
            )
            mqttc.publish(
                "tele/PDUTelnet/%s.%s/SENSOR" % (pdu_name, port_info["name"]), 
                json.dumps({**fields, **tags}, cls = NumpyEncoder)
            )

            for field in fields.keys():
                prom_pdu_power.labels(
                    field = field,
                    port = int(port_info["outlet_id"]),
                    port_name = "%s.%s" % (pdu_name, port_info["name"]),
                    host = pdu_ip
                ).set(fields[field])
                prometheus_client.push_to_gateway("%s:9091" % PUSHGATEWAY_HOST, job = "telnetPDU", registry = registry)

            influxdb_points.append({"measurement": "tasmota_power", "tags": {"plug": "%s.%s" % (pdu_name, port_info["name"])}, "fields": tasmota_fields})
            influxdb_points.append({"measurement": "pdu_power", "tags": tags, "fields": fields})

    mqttc.disconnect()
    write_api = influxc.write_api(write_options = SYNCHRONOUS)
    write_api.write(
        os.environ["DOCKER_INFLUXDB_INIT_BUCKET"],
        os.environ["DOCKER_INFLUXDB_INIT_ORG"],
        influxdb_points,
        write_precision = WritePrecision.S
    )


if __name__ == "__main__":
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config.env")
    if os.path.exists(env_path):
        import dotenv
        dotenv.load_dotenv(dotenv_path = env_path)
        INFLUXDB_HOST = "mqtt.athome"
        MQTT_HOST = "mqtt.athome"
        PUSHGATEWAY_HOST = "mqtt.athome"
    else:
        MQTT_HOST = "mqtt"
        INFLUXDB_HOST = "influxdb"
        PUSHGATEWAY_HOST = "pushgateway"

    asyncio.run(main())
