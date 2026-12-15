#!/usr/bin/env bash
# Host tests for firmware logic (no ESP32 needed). Simulated signals only.
set -euo pipefail
cd "$(dirname "$0")"
g++ -std=c++17 -Wall -Wextra -O1 -o /tmp/iomt_logic_tests test_logic.cpp
/tmp/iomt_logic_tests
