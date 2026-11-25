#!/usr/bin/env python3
import argparse
import json
import math
import os
import random
import socket
import sys
import threading
import time
from collections import deque
from pathlib import Path

import paho.mqtt.client as mqtt

ROOT = "m2i2a/equipe12/"
TOPIC_SENSORS = ROOT + "edge/capteurs"
TOPIC_STATUS = ROOT + "edge/status"
TOPIC_VERDICTS = ROOT + "fog/resultats"
TOPIC_MODEL = ROOT + "edge/commande/modele"
DEFAULT_CRED_FILE = Path.home() / ".ecobuilding-ai" / "broker.env"

EM_DEFAULT = {"l_hi": 1200, "mr_w": 2, "m_w": 1, "l_w": 2, "bias": 2}

def read_password(key, creds_file=None):
    pass

def sensor_values(scenario, hour, rng):
    pass

def plausible(t, h, l):
    pass

def edge_infer(l, m, mr, em):
    pass

class EdgeNode:

    def __init__(self, args):
        pass

    def sample(self):
        pass

    def step(self):
        pass

    def flush(self):
        pass

    def publish_status(self):
        pass

def dumps(obj):
    pass

def local_ip(broker, port):
    pass

def main():
    pass

if __name__ == "__main__":
    main()
