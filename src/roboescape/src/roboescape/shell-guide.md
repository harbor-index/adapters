Shell interface
Run `robot start` to warm up the simulator. Check `robot status` until ready. Startup may take several minutes.
Run `robot observe` for the first observation. `robot help` lists the six tools, arguments and limits.
Use `robot TOOL 'JSON'`, for example `robot wait '{"seconds":0.2}'`. Each observation includes the path to a JPEG with all three views. The state and image are saved under observations/ in the working directory.
Keep the final call for `robot finish`. This ends the episode and saves the simulator verdict for grading.
