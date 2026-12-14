"""Count executed state-machine rule invocations, including retries/shrink replays."""
from collections import Counter

operations = Counter()
sequences = Counter()

def count_step(machine, action):
    operations[(machine, action)] += 1

def count_sequence(machine):
    sequences[machine] += 1
