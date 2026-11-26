on run argv
    set dashboardURL to item 1 of argv
    set localAlias to item 2 of argv
    tell application "Google Chrome"
        repeat with w in windows
            repeat with i from 1 to (count tabs of w)
                set tabURL to URL of tab i of w
                if tabURL starts with dashboardURL or tabURL starts with localAlias then
                    set active tab index of w to i
                    set minimized of w to false
                    set index of w to 1
                    activate
                    return "Selected existing dashboard tab."
                end if
            end repeat
        end repeat
        if (count windows) is 0 then
            make new window
            set URL of active tab of front window to dashboardURL
        else
            set minimized of front window to false
            tell front window
                make new tab at end of tabs with properties {URL:dashboardURL}
                set active tab index to count tabs
            end tell
        end if
        activate
        return "Opened dashboard tab."
    end tell
end run
