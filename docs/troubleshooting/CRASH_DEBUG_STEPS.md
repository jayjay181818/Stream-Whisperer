# Crash Debugging Steps

## Current Status
Application crashes with: `QThread: Destroyed while thread '' is still running`  
Error Code: 3221226505 (Windows STATUS_STACK_BUFFER_OVERRUN)

## Test 1: Disable Modern Components
**Action**: Set `use_modern_components = False`  
**Purpose**: Determine if crash is from new code or pre-existing  
**Status**: Testing now...

## Possible Causes

### 1. Theme Manager
The theme manager is initialized and applied to the application. Could be creating a background thread.

### 2. Notification Manager  
The notification manager is initialized as a singleton. Could be holding resources.

### 3. DetachableTranscriptWindow
Created during MainWindow.__init__ but never shown. Could be causing issues.

### 4. Audio Worker Thread
Although not started, the worker class might be imported and causing issues.

## Next Steps

### If Classic UI Works:
- Issue is in modern components
- Check StatusIndicator timer
- Check ModernTranscriptPanel animations
- Check ModernConnectionPanel signals

### If Classic UI Also Crashes:
- Issue is pre-existing
- Check DetachableTranscriptWindow initialization
- Check theme manager initialization  
- Check notification manager initialization
- Might be related to recent theme integration

## Temporary Workaround

If modern components are the issue:
```python
# In gui/main_window.py line 508
self.use_modern_components = False
```

If theme system is the issue:
```python
# Comment out in gui_translator.py
# theme_manager = get_theme_manager()
# theme_manager.apply_to_application(app)
```

If notification system is the issue:
```python  
# Comment out in gui_translator.py
# get_notification_manager(window)
```

## Root Cause Hypothesis

Most likely cause: **DetachableTranscriptWindow** creating a hidden window with special flags might be causing thread issues on Windows when combined with the new theme system.

The window is created with:
- Frameless window hint
- Always on top hint  
- Translucent background
- But never shown

This might be causing Windows to create a rendering thread that isn't properly cleaned up.

## Fix Ideas

1. **Lazy initialization**: Don't create DetachableTranscriptWindow until needed
2. **Proper parent**: Give it the MainWindow as parent (but might break independence)
3. **Delay creation**: Create after MainWindow is shown
4. **Check theme application**: Theme might be affecting hidden windows

---

**Current Test**: Waiting for classic UI test results...

