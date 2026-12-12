"""Small, reviewable edits applied only to a verified build copy of ARM3 and HazardUnit."""
from sim import change


def repair(a, h):
    # Mul_Done is high at the RF's falling edge, but gone by the next rising edge.
    # Remember the losing WB request across that half-cycle. Replay it by holding
    # W and all upstream stages at the next posedge. Suppress repeated effects.
    a = change(a,"always @(negedge CLK) M_Busy_Prev <= M_BusyE;",
               """always @(negedge CLK or posedge Reset)
        if (Reset) M_Busy_Prev <= 0;
        else M_Busy_Prev <= M_BusyE;""")
    a = change(a,"wire StructuralStall = Mul_Done ;","""reg retry;
    always @(negedge CLK or posedge Reset)
        if (Reset) retry <= 0;
        else retry <= Mul_Done && RegWriteW;
    wire StructuralStall = retry;""")
    a = change(a,"StructuralStall ? 1'b1           : RegWriteW","!Reset && (Mul_Done || RegWriteW)")
    a = change(a,"assign MemWrite = MemWriteM;","assign MemWrite = MemWriteM && !Reset && !retry;")
    a = change(a,".FlagW(FlagWE)",".FlagW((Reset || retry) ? 2'b00 : FlagWE)")
    a = change(a,"if (FlushD) InstrD <= 32'b0;",
               "if (Reset || (FlushD && !Real_StallD)) InstrD <= 32'hf0000000;")
    a = change(a,"if (FlushE) begin","if (Reset || (FlushE && !Real_StallE)) begin")
    a = change(a,"else*/ if (Real_StallM) begin","""else*/ if (Reset) begin
            InstrM <= 0; RegWriteM <= 0; MemWriteM <= 0; MemtoRegM <= 0;
            OpResultM <= 0; WriteDataM <= 0; RA2M <= 0; WA3M <= 0;
        end else if (Real_StallM) begin""")
    a = change(a,"if (Real_StallW) begin","""if (Reset) begin
            InstrW <= 0; RegWriteW <= 0; MemtoRegW <= 0;
            ReadDataW <= 0; OpResultW <= 0; WA3W <= 0;
        end else if (Real_StallW) begin""")
    # The original MOV R0,R0 delay word decoded as ADD R0,R0,R0.
    a = change(a,"assign OpResultE = ALUResultE;",
               """wire mov_e = InstrE[27:26] == 0 && InstrE[24:21] == 4'b1101;
    assign OpResultE = mov_e ? SrcBE : ALUResultE;""")
    # Honor the instruction predicate. D must wait for a free multiplier,
    # a pending read (including store data), or an overlapping destination.
    a = change(a,"reg [3:0] M_WA3E;","""reg [3:0] M_WA3E;
    wire issue_mul = M_StartE && M_WriteE && !Reset && !Real_StallE;
    wire [3:0] owner = issue_mul ? WA3E : M_WA3E;
    wire pending_dependency = M_BusyE && !BranchTakenD &&
        (M_StartD || (RegWD && !NoWriteD && WA3D == owner) ||
         RA1D == owner || ((!ALUSrcD || MemWD) && RA2D == owner));""")
    a = change(a,"if (M_StartE) M_WA3E", "if (issue_mul) M_WA3E")
    a = change(a,".Start(M_StartE)",".Start(issue_mul)")
    a = change(a,".M_StartE(M_StartE)",".M_StartE(issue_mul), .pending_dependency(pending_dependency)")
    # A completed multiply is already in the RF before decode can read it.
    # Disable the stale bypass (M_WA3E used to persist forever).
    a = change(a,".M_WA3E(M_WA3E)",".M_WA3E(M_BusyE ? M_WA3E : 4'd0)")
    h = change(h,"module HazardUnit(","module HazardUnit(\n    input pending_dependency,")
    h = change(h,"wire MulDependency = MulStartHazard || MulBusyHazard;",
               "wire MulDependency = pending_dependency;")
    for stage in "FD":
        h = change(h,f"assign Stall{stage} = Ldrstall || MulDependency;",
                   f"assign Stall{stage} = !PCSrcE && (Ldrstall || MulDependency);")
    return a,h
