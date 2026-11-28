Feature: The case builder keeps the port on the mesh
  openems_check/case.py thin() merges mesh lines closer than a tolerance. Lines in `keep` (the port, the board
  edges) must survive: when one was dropped on 2026-11-27 the port was never excited.

  Scenario: A protected line survives a close neighbor on either side
    Given the lines 0, 1.00, 1.05, 2 and the protected line 1.05
    When the lines are thinned with a tolerance of 0.07
    Then the result is 0, 1.05, 2

  Scenario: A protected line that is first in sorted order survives
    Given the lines 0, 1.00, 1.05, 2 and the protected line 1.00
    When the lines are thinned with a tolerance of 0.07
    Then the result is 0, 1.00, 2

  Scenario: Two protected lines both stay even when closer than the tolerance
    Given the lines 0, 1.00, 1.05, 2 and the protected lines 1.00 and 1.05
    When the lines are thinned with a tolerance of 0.07
    Then the result is 0, 1.00, 1.05, 2

  Scenario: Unprotected close lines merge
    Given the lines 0, 1.00, 1.05, 2 and the protected line 0
    When the lines are thinned with a tolerance of 0.07
    Then the result has 3 lines

  Scenario: A small synthetic snapshot builds a mesh in setup-only mode
    Given an openEMS Python is available
    When the case is built with --setup-only for the tiny snapshot
    Then the exit code is 0 and the output has a mesh line count with the port line on the mesh
