[doc("Preview your session's scratch or permanently delete eligible files with 'delete'.")]
clean-agent-temps mode="preview":
    @python3 -I {{quote(source_directory() / ".." / "scripts" / "agent_temps.py")}} {{quote(mode)}}
