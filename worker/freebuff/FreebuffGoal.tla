------------------------- MODULE FreebuffGoal -------------------------
VARIABLE state

Init == state = "StartingApp"

Decision == CASE state = "StartingApp" -> "wait for app"
              [] state = "WaitingForFirstMessage" -> "wait for input"
              [] state = "EnteringGoal" -> "send goal"
              [] state = "WorkingOnGoal" -> "wait for reply"
              [] state = "ChatIdle" -> "reinstate goal"
              [] state = "HourBoundary" -> "continue same chat"
              [] state = "DailyUsageExhausted" -> "stop"

Next == CASE Decision = "wait for app" -> state' = "WaitingForFirstMessage"
          [] Decision = "wait for input" -> state' = "EnteringGoal"
          [] Decision \in {"send goal", "reinstate goal", "continue same chat"} ->
               state' \in {"WorkingOnGoal", "HourBoundary", "DailyUsageExhausted"}
          [] Decision = "wait for reply" ->
               state' \in {"ChatIdle", "HourBoundary"}
          [] Decision = "stop" -> UNCHANGED state

Spec == Init /\ [][Next]_state /\ WF_state(Next)
IdleReinstatesGoal == [](state = "ChatIdle" => Decision = "reinstate goal")
StopStaysStopped == [](state = "DailyUsageExhausted" => [] (Decision = "stop"))
StartupProgress == (state = "StartingApp") ~> (state = "EnteringGoal")
=======================================================================
