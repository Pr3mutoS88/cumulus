#!/bin/sh
# Installiert Pakete auf dem GitHub-Rechner, robust gegen langsame Spiegel.
# Kurze Zeitlimits je Datei, Wiederholungen, und ab dem zweiten Versuch der
# Hauptserver archive.ubuntu.com statt des (manchmal hängenden) Cloud-Spiegels.
# Aufruf: sh .github/apt-install.sh paket1 paket2 ...
set -u
APT="-o Acquire::Retries=3 -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20 -o Dpkg::Use-Pty=0"
for attempt in 1 2 3; do
    echo "apt-Versuch $attempt"
    if [ "$attempt" -gt 1 ]; then
        sudo sed -i -E 's#https?://[a-z0-9.-]*(azure|ec2)[a-z0-9.-]*\.ubuntu\.com/ubuntu#http://archive.ubuntu.com/ubuntu#g' \
            /etc/apt/sources.list /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list 2>/dev/null
    fi
    if timeout 240 sudo apt-get $APT update -q &&
       timeout 300 sudo apt-get $APT install -y -q --no-install-recommends "$@"; then
        exit 0
    fi
    sleep 10
done
echo "::error::Pakete konnten nach 3 Versuchen nicht installiert werden"
exit 1
