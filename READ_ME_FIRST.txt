Team 17 - update of 25 Nov 2026 (first full hardware test)

This zip has the same layout as the GitHub repository
(embedded-linux-secure-enclosure-project). Upload its content over the
repository root: config/, docs/, gateway/, tools/, Team17_Pico/.

Delete on GitHub if still there (replaced earlier):
  gateway/shell_scripts/gateway_status_page.sh
  gateway/__pycache__/

What changed today: see docs/security_and_tests.md, section 6.
Changed files: gateway/gateway.py, gateway/www/dashboard.js,
docs/security_and_tests.md, Team17_Pico/07_tamper_test.py, 08_main.py,
11_health_node_esp8266_tls.py, README.md.
New since the last upload (16 Nov): Team17_Pico/10a_esp_blink.py,
10b_esp_wifi_check.py, 12_operator_console.py, and the new 09_link_tester.py.

NEVER upload: any .key or .der file, ca.key, node_config.py,
readme.txt, or anything from the "rpi stuff" folder.
