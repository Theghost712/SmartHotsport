# Load tests

| Script | Checks | Target (SRS 4.1, 4.5) |
| --- | --- | --- |
| `locustfile.py` | Portal pages, voucher check, payment start and polling; owner dashboard API | Portal p95 under 2 s on 3G-like links; API p95 under 1 s at 500 businesses |
| `radius_load.sh` | FreeRADIUS login answers from the SQL views | p95 under 200 ms (NFR-002) |

Run both against **staging** loaded with `seed_demo` data scaled up, before the pilot
and again before public launch. Record results in the test report (SDLC test plan,
section on performance testing).
