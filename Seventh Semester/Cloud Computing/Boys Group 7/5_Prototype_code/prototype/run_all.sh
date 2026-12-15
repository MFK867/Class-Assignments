#!/usr/bin/env bash
# Reproduce the whole prototype end to end (about 1 minute on a laptop CPU).
set -euo pipefail
pip install -r requirements.txt
python generate_data.py --term 1 --out data/students.csv
python generate_data.py --term 2 --seed 7 --out data/students_term2.csv
python train.py --version v1 --data data/students.csv
python train.py --version v2 --data data/students_term2.csv --champion risk-v1
python approve.py risk-v1 --reviewer advising-lead
python approve.py risk-v2 --reviewer advising-lead
python benchmark.py
python plot_results.py
