package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"runtime"
	"strconv"
	"syscall"
	"time"
)

func main() {
	root := flag.String("root", "", "path to the source checkout")
	python := flag.String("python", "", "Python interpreter with Zhixu dependencies installed")
	workspace := flag.String("workspace", "", "directory for the local workspace")
	port := flag.Int("port", 0, "loopback port (0 chooses a free port)")
	noBrowser := flag.Bool("no-browser", false, "print the local URL without opening a browser")
	flag.Parse()

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := run(ctx, *root, *python, *workspace, *port, *noBrowser); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func run(ctx context.Context, root, python, workspace string, port int, noBrowser bool) error {
	if port < 0 || port > 65535 {
		return errors.New("port must be between 0 and 65535")
	}
	root, err := sourceRoot(root)
	if err != nil {
		return err
	}
	python, err = pythonPath(root, python)
	if err != nil {
		return err
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		return err
	}
	logDir := filepath.Join(cache, "Zhixu")
	if err := os.MkdirAll(logDir, 0700); err != nil {
		return err
	}
	logPath := filepath.Join(logDir, "desktop.log")
	logFile, err := os.OpenFile(logPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0600)
	if err != nil {
		return err
	}
	defer logFile.Close()

	runDir, err := os.MkdirTemp("", "zhixu-desktop-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(runDir)
	readyPath := filepath.Join(runDir, "ready.json")
	args := []string{
		filepath.Join(root, "apps", "desktop", "local_app.py"),
		"--port", strconv.Itoa(port), "--ready-file", readyPath, "--watch-stdin",
	}
	if workspace != "" {
		args = append(args, "--workspace", workspace)
	}
	cmd := exec.Command(python, args...)
	cmd.Stdout, cmd.Stderr = logFile, logFile
	child, err := startChild(cmd)
	if err != nil {
		return err
	}
	defer child.stop()
	startup, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	ready, err := child.awaitReady(startup, readyPath)
	if err != nil {
		if ctx.Err() != nil {
			return nil
		}
		return fmt.Errorf("local service failed to start: %w (see %s)", err, logPath)
	}
	if noBrowser {
		fmt.Println(ready.browserURL())
	} else {
		fmt.Println(ready.url())
		if err := openBrowser(ready.browserURL()); err != nil {
			fmt.Fprintln(os.Stderr, "could not open browser:", err)
			fmt.Println(ready.browserURL())
		}
	}
	select {
	case <-ctx.Done():
		return nil
	case <-child.done:
		return fmt.Errorf("local service stopped: %v (see %s)", child.waitErr, logPath)
	}
}

func sourceRoot(explicit string) (string, error) {
	if explicit != "" {
		root, err := filepath.Abs(explicit)
		if err != nil {
			return "", err
		}
		if isCheckout(root) {
			return root, nil
		}
		return "", fmt.Errorf("source checkout was not found at %s", root)
	}
	current, _ := os.Getwd()
	executable, _ := os.Executable()
	for _, directory := range []string{current, filepath.Dir(executable)} {
		for directory != "" {
			if isCheckout(directory) {
				return directory, nil
			}
			parent := filepath.Dir(directory)
			if parent == directory {
				break
			}
			directory = parent
		}
	}
	return "", errors.New("source checkout was not found; set -root")
}

func isCheckout(root string) bool {
	info, err := os.Stat(filepath.Join(root, "apps", "desktop", "local_app.py"))
	return err == nil && !info.IsDir()
}

func pythonPath(root, explicit string) (string, error) {
	if explicit != "" {
		return exec.LookPath(explicit)
	}
	bin := filepath.Join(".venv", "bin", "python")
	if runtime.GOOS == "windows" {
		bin = filepath.Join(".venv", "Scripts", "python.exe")
	}
	for _, candidate := range []string{filepath.Join(root, bin), "python3", "python"} {
		if found, err := exec.LookPath(candidate); err == nil {
			return found, nil
		}
	}
	return "", errors.New("Python was not found; set -python")
}

func openBrowser(url string) error {
	var command *exec.Cmd
	switch runtime.GOOS {
	case "darwin":
		command = exec.Command("open", url)
	case "windows":
		command = exec.Command("rundll32", "url.dll,FileProtocolHandler", url)
	default:
		command = exec.Command("xdg-open", url)
	}
	if err := command.Start(); err != nil {
		return err
	}
	go func() { _ = command.Wait() }()
	return nil
}
