# Raid assignments (docs/assignments.md): each raid night's officers keep assignment sheets, each with its own number and
# its own roster from a Raid-Helper export, that its raiders read on the Raid page and the Toad Bot posts to Discord.
Feature: HUB ASSIGN

  @ears_event_driven @raid_leader @phase_2_7
  Scenario: REQ-HUB-ASSIGN-001 When a raid night's officer starts an assignment sheet and saves its groups, the hub shall keep each line with its raid marker and each group's free-form notes under the sheet's own number, and record both on the audit log
    Given a Wednesday officer
    When the Wednesday officer starts a sheet called "Molten Core"
    And saves "Dagerin" on "kicks" with the "skull" marker and the notes "Casters first"
    Then another Wednesday officer sees sheet "Molten Core" with "Dagerin" on "kicks" with the "skull" marker and the notes "Casters first"
    And the audit log records "assignments.add" and "assignments.save" for Wednesday

  @ears_event_driven @raid_leader @phase_2_7
  Scenario: REQ-HUB-ASSIGN-002 When a raid night's officer loads a Raid-Helper export onto a sheet, the hub shall make its sign-ups the sheet's roster with each one's class, spec and role, marking those not confirmed yet, and keep the sheet's assignments
    Given a Wednesday officer
    And a Wednesday sheet called "Molten Core" with "Dagerin" on "kicks"
    When the Wednesday officer loads a Raid-Helper export seating "Rezz" as "Tank" "Protection" and "Baedan" as "Paladin" "Holy1"
    Then the sheet's roster is "Rezz" as a "warrior-protection" "tank" and "Baedan" as a "paladin-holy" "healer"
    And "Latecomer" is on the roster as not confirmed yet
    And "Dagerin" is still on "kicks"

  @ears_state_driven @raid_leader @phase_2_7
  Scenario: REQ-HUB-ASSIGN-003 While a sheet is not shared, the hub shall show it to the raid night's officers only; once an officer shares it, the hub shall show it read only to that night's raiders and to no other night's
    Given a Wednesday officer
    And a Wednesday sheet called "Molten Core" with "Dagerin" on "kicks"
    Then a Wednesday raider sees no sheets and may not change them
    When the Wednesday officer shares the sheet
    Then a Wednesday raider sees sheet "Molten Core"
    And a Sunday raider is refused Wednesday's sheets

  @ears_unwanted_behavior @raid_leader @phase_2_7
  Scenario: REQ-HUB-ASSIGN-004 If a raider or another raid night's officer tries to start, save, load a roster onto, draw or delete a night's sheet, then the hub shall refuse it and change nothing
    Given a Wednesday officer
    And a Wednesday sheet called "Molten Core" with "Dagerin" on "kicks"
    When a Sunday officer tries every change to the sheet
    Then every change is refused as forbidden
    And a Wednesday raider's every change is refused as forbidden
    And the sheet still holds only "Dagerin" on "kicks"

  @ears_unwanted_behavior @raid_leader @phase_2_7
  Scenario: REQ-HUB-ASSIGN-005 If an officer saves a sheet that another officer saved after they opened it, then the hub shall refuse it as a conflict and keep the newer save
    Given a Wednesday officer
    And a Wednesday sheet called "Molten Core" with "Dagerin" on "kicks"
    When another Wednesday officer saves "Hozx" on "kicks" first
    And the Wednesday officer saves "Covidweber" on "kicks" from the sheet as they opened it
    Then the save is refused as a conflict
    And the sheet still holds only "Hozx" on "kicks"

  @ears_event_driven @raid_leader @phase_2_7
  Scenario: REQ-HUB-ASSIGN-006 When the Toad Bot asks for a sheet's picture for the member who used /postassigns, the hub shall draw the sheet as a PNG for that night's officers and refuse anyone else
    Given a Wednesday officer
    And a Wednesday sheet called "Molten Core" with "Dagerin" on "kicks"
    When the Toad Bot asks for the sheet's picture for the Wednesday officer
    Then it gets a PNG picture
    And the Toad Bot asking for a Wednesday raider is refused as forbidden

  @ears_ubiquitous @raid_leader @phase_2_7
  Scenario: REQ-HUB-ASSIGN-007 Each raid night's officer section shall link to the night's assignments, and its Raid page shall show the sheets its officers share
    Given the night's officer section
    Then it links to the night's assignments
    And the Raid page shows the night's assignments
