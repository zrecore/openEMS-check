Feature: A long openEMS run that can never finish is stopped early
  scripts/antenna/openems_guard.py runs a smoke test and then watches the real run.
  Exit codes: 0 finished, 3 the model cannot work (zero energy, NaN, unused port, instability),
  4 stalled, 5 energy flat or still rising long after the pulse.

  Scenario: A healthy console line is read
    Given the line "[@  5h53m06s] Timestep:       256629 || Speed:  176.9 MC/s ( 8.37 TS/s) || Energy: ~1.16e-16 (-27.79dB)"
    When the line is parsed
    Then the step is 256629 and the energy is 1.16e-16 and the time is 21186 seconds

  Scenario: Zero energy after the grace period fails
    Given a run with zero energy at every line up to step 3000
    When the lines are checked with a grace of 2000 steps
    Then the run fails with code 3 at the first line past step 2000
    And no check fails before step 2000

  Scenario: NaN energy fails at once
    Given a healthy run whose energy becomes nan at step 5000
    When the lines are checked with a grace of 2000 steps
    Then the run fails with code 3 at step 5000

  Scenario: A rise of more than 6 dB above the highest energy seen fails
    Given a run that peaks, decays 20 dB, then rises 7 dB above its peak
    When the lines are checked with a grace of 2000 steps
    Then the run fails with code 3 mentioning instability
    And a rise of 5 dB above the peak after the same decay does not fail

  Scenario: Energy that never peaks fails after the rise limit
    Given a run whose energy rises at every line up to step 200000
    When the lines are checked with a rise limit of 150000 steps
    Then the run fails with code 5 at the first line past step 150000
    And a run that peaks at step 50000 and decays does not fail

  Scenario: Flat energy fails
    Given a run with an identical nonzero energy on 10 lines past the grace
    When the lines are checked with a grace of 2000 steps
    Then the run fails with code 5

  Scenario: An unused port primitive fails but an unused copper primitive does not
    Given the line "Warning: Unused primitive (type: Box) detected in property: port_excite_1!"
    Then the event is a port warning
    And the line "Warning: Unused primitive (type: LinPoly) detected in property: copper!" is no event

  Scenario: The end of a decaying run is projected
    Given a run decaying at 1 dB per 1000 steps from the peak at step 50000
    When the end is projected to -33 dB
    Then the projected step is within 2 percent of 83000

  Scenario: A slow projection warns once and does not kill
    Given a run decaying 1 dB per 10000 steps from step 50000 with a cap of 100000 steps
    When the lines are checked with a grace of 2000 steps
    Then exactly one warning mentions the step cap and no check fails

  Scenario Outline: A saved console log is judged
    Given the log file "<log>"
    When its lines are checked with a grace of 2000 steps
    Then the log <verdict>

    Examples:
      | log         | verdict                 |
      | healthy.log | passes                  |
      | zero.log    | fails with code 3       |
      | port.log    | has an unused port line |

  Scenario: The end criterion is read from the command
    Given the command "python -I openems_case.py a.json out --end 1e-3 --nts 1000"
    Then the target is -30 dB and the cap is 1000 steps and the smoke outdir is "out_smoke"

  Scenario: A good command exits 0
    Given a fake command "good"
    When the guard runs it with a smoke of 3000 steps
    Then the exit code is 0 and the smoke folder is gone

  Scenario Outline: A bad fake command is stopped
    Given a fake command "<kind>"
    When the guard runs it with a smoke of 3000 steps
    Then the exit code is <code> and the message says "<reason>"

    Examples:
      | kind   | code | reason  |
      | zero   | 3    | energy  |
      | nan    | 3    | nan     |
      | port   | 3    | port    |
      | stall  | 4    | stalled |

  Scenario: A stalled run's process is killed
    Given a fake command "stall"
    When the guard runs it with a stall limit of 0.03 minutes
    Then the exit code is 4 and the stalled message appears

  Scenario: The long-window projection of a real ring-down is close to the real end
    Given the log file "c05_excerpt.log" read as a run
    When the end is projected to -33 dB
    Then the projected step is within 20 percent of 310000

  Scenario: A noisy synthetic decay projects within 20 percent and does not warn
    Given a noisy run decaying 0.1 dB per 1000 steps from step 50000 to step 250000
    When the end is projected to -33 dB
    Then the projected step is within 20 percent of 380000
    And no warning is raised with a cap of 600000

  Scenario: A very slow decay warns after three agreeing projections
    Given a noisy run decaying 0.01 dB per 1000 steps from step 50000 to step 250000
    When the lines are checked with a grace of 2000 steps and a cap of 600000
    Then exactly one warning mentions the step cap and no check fails

  Scenario: The excitation length sets when the trend checks start
    Then the excitation length 26751 gives trend checks from step 32101

  Scenario: Energy swings during the excitation are not an instability
    Given a run whose energy dips 11 dB and swings back 11 dB at step 18270
    When the lines are checked with the excitation ending at step 32101
    Then no check fails

  Scenario Outline: No false alarm on any healthy log we have
    Given the healthy log "<log>"
    When the log is replayed through the guard
    Then the guard neither fails nor warns

    Examples:
      | log             |
      | z08_windows.log |
      | healthy.log     |
      | c05_excerpt.log |

  Scenario: A 20 dB dip and a swing back to the peak after the excitation is not an instability
    Given a run whose energy dips 20 dB and swings back 20 dB at step 40000
    When the lines are checked with the excitation ending at step 30000
    Then no check fails
