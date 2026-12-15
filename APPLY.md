# Apply (cumulative: includes every earlier fix; your secrets.h, .secrets/, keys and database are untouched)

```bash
cd ~/healthcare-recovery
cp -r working-copy working-copy-backup-$(date +%Y%m%d-%H%M)
unzip -o ~/Downloads/iomt-final5.zip -d /tmp/iomt5
rsync -av /tmp/iomt5/iomt-final5/project/   working-copy/
rsync -av /tmp/iomt5/iomt-final5/dashboard/ <your dashboard folder>/

cd working-copy
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests 2>&1 | tail -15     # includes the new attack tests
.venv/bin/python scripts/run_attack_demo.py --no-color                          # the defense demo + report
```
Then re-upload firmware/iomt_esp32/iomt_esp32.ino (Serial Monitor must print: Firmware build: r9-2026-11-28).
