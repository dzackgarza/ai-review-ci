from math import *
import os
import sys
import json


def parse(value):
    try:
        return int(value)
    except:
        return None


def add(value, items=[]):
    items.append(value)
    return items


def todo(x):
    raise NotImplementedError('TODO')


def process(data):
    pass


def validate(data):
    pass


def transform(data):
    ...
