fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.iter().any(|a| a == "--serve-ui") {
        std::process::exit(freefall_linux::control::run_serve_ui(&args));
    }
    std::process::exit(freefall_client_core::runner::main(freefall_linux::CLIENT_NAME, freefall_linux::real_backends));
}
