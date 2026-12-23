nx(1)

# NAME

nx - manage packages and flakes in a NixOS configuration

# SYNOPSIS

*nx* *setup*

*nx* *install* [*-H*] _package_...

*nx* *remove* [*-H*] _package_

*nx* *upgrade*

*nx* *flake* [*install*] [*-H*] _url_

*nx* *flake* *remove* [*-H*] _name_

*nx* *flake* *upgrade*

*nx* [*-h* | *-v*]

# DESCRIPTION

*nx* edits your NixOS or Home Manager configuration and then runs
*nixos-rebuild switch --flake*. The flake root must contain *flake.nix*,
even when flake support is disabled. If the rebuild fails, the edited files
are restored.

Run *nx setup* first, without sudo.

# COMMANDS

*setup*
	Create or change the nx configuration.

*install* _package_...
	Ask for stable or unstable, then install the packages. Each name must
	match a package attribute exactly; if one is missing, nothing is installed.

*remove* _package_
	Remove a package after confirmation.

*upgrade*
	Rebuild and switch. Does not update flake inputs.

*flake* [*install*] _url_
	Inspect a flake and install the selected outputs.

*flake remove* _name_
	Remove a flake added by nx.

*flake upgrade*, *flake update*
	Run *nix flake update* (all inputs, including nixpkgs), then rebuild.

# OPTIONS

*-H*, *--home*, *-home*
	Target home.nix instead of configuration.nix. Requires Home Manager to be
	enabled. Not accepted by *upgrade* or *flake upgrade*.

*-i*, *-r*, *-u*, *-f*
	Short forms of *install*, *remove*, *upgrade* and *flake*.

*-h*, *--help*
	Show help.

*-v*, *--version*
	Show the version.

# FILES

_~/.config/nx/config.toml_
	nx configuration.

_/etc/nixos/.nx-backup/_
	Backups used for rollback.

# EXAMPLES

```
nx install btop git
nx -i -H firefox
nx flake github:owner/repo
```

# BUGS

Many failed operations still exit with status 0. Do not rely on the exit
status in scripts.

Report bugs at https://github.com/9-pixels/nxXtend/issues
