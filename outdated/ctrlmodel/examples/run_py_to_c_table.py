from pathlib import Path
from ctrlmodel import CTableExporter, SchemaCompiler

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "configs"
C_DIR = ROOT / "c_runtime"


def main() -> None:
    compiler = SchemaCompiler([CONFIG_DIR / "schemas", CONFIG_DIR / "sim"])
    mcu_pipe = compiler.compile("GimbalSilSim", target_unit="gimbal_mcu")

    print(f"Compiled '{mcu_pipe.schema_id}' (unit='{mcu_pipe.unit}'): "
          f"{len(mcu_pipe.table)} rows, pool_size={len(mcu_pipe._pool)}")
    print("Domains:", mcu_pipe.index_names)

    CTableExporter.export(
        pipe=mcu_pipe,
        out_dir=C_DIR,
        table_sym="g_ctrl_exec_table",
        macro_prefix="CTRL",
    )
    print(f"Exported C execution table to: {C_DIR}")


if __name__ == "__main__":
    main()
