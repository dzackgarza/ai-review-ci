------------------------- MODULE FreebuffGoal -------------------------
EXTENDS Naturals

VARIABLES ui, hours, price, active, turn, result
vars == <<ui, hours, price, active, turn, result>>

Init == /\ ui = "idle" /\ hours \in 0..3 /\ price \in 1..2
        /\ active \in BOOLEAN /\ turn = "initial" /\ result = "running"
Decision == CASE ui = "idle" -> CASE turn = "initial" -> "goal"
                                   [] turn = "dropped" -> "resend"
                                   [] OTHER -> "continue"
              [] ui = "confirm" -> "enter"
              [] ui = "refused" -> IF hours = 0 THEN "exhausted" ELSE "cheaper"
              [] ui = "completed" -> "complete"
              [] ui = "blocked" -> "stop"
              [] OTHER -> "wait"

Submit == /\ Decision \in {"goal", "resend", "continue"}
          /\ ui' = IF active THEN "busy" ELSE "admission"
          /\ UNCHANGED <<hours, price, active, turn, result>>
Admit == /\ ui = "admission"
         /\ ui' = IF hours < price THEN "refused" ELSE "confirm"
         /\ UNCHANGED <<hours, price, active, turn, result>>
Choose == /\ Decision = "cheaper" /\ price' = 1 /\ ui' = "admission"
          /\ UNCHANGED <<hours, active, turn, result>>
StartHour == /\ Decision = "enter" /\ hours' = hours - price
             /\ ui' = "busy" /\ active' = TRUE
             /\ UNCHANGED <<price, turn, result>>
Reply == /\ ui = "busy" /\ ui' \in {"idle", "completed", "blocked"}
         /\ turn' = "next" /\ UNCHANGED <<hours, price, active, result>>
Expire == /\ active /\ ui \in {"busy", "idle"} /\ ui' = "idle"
          /\ active' = FALSE
          /\ IF ui = "busy" THEN turn' \in {"interrupted", "dropped"}
                            ELSE turn' = turn
          /\ UNCHANGED <<hours, price, result>>
Stop == /\ Decision \in {"complete", "exhausted", "stop"} /\ result' = Decision
        /\ UNCHANGED <<ui, hours, price, active, turn>>
Tick == /\ result = "running"
        /\ (Submit \/ Admit \/ Choose \/ StartHour \/ Reply \/ Expire \/ Stop)
Spec == Init /\ [][Tick]_vars /\ WF_vars(Tick) /\ WF_vars(Expire)
NoBusyInput == ui = "busy" => Decision = "wait"
Affordable == ui = "confirm" => hours >= price
Exhausted == result = "exhausted" => (~active /\ hours = 0)
Resume == (ui = "idle" /\ turn = "interrupted") => Decision = "continue"
RetryDropped == (ui = "idle" /\ turn = "dropped") => Decision = "resend"
TerminalProgress == (result = "running" /\ Decision \in {"complete","exhausted","stop"})
                    ~> (result # "running")
EventuallyStops == <>(result # "running")
=============================================================================
