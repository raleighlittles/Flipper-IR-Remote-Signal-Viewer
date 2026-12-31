# About

Simple script for visualizing the infrared signals from an IR file that is stored on a Flipper. 
See: [https://github.com/Lucaslhm/Flipper-IRDB](https://github.com/Lucaslhm/Flipper-IRDB) for more examples of such files

# Usage

Install dependencies first

```
usage: flipper_ir_plot.py [-h] [-o OUT] [-f {png,svg,pdf}] [-b NAME] [--gap US] [--row-ms MS] [--dpi DPI] ir_file

Plot the raw signals in a Flipper Zero .ir file, one image per button.

positional arguments:
  ir_file

options:
  -h, --help            show this help message and exit
  -o, --out OUT         output folder (default: <file name>_plots next to the .ir file)
  -f, --format {png,svg,pdf}
  -b, --button NAME     only plot this button; repeat for more
  --gap US              a space this long or longer starts a new frame (default: 10000 µs)
  --row-ms MS           longest stretch of a frame on one row (default: 26 ms)
  --dpi DPI
main
```

# Example output

![example-1](./output-examples/On.png)