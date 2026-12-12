// Peer observer for the unmodified testbench. No drives.
`timescale 1ns/1ps
`define SOC tb_Processor_System.uut
module observe;
    integer starts=0, iter=0;
    always @(posedge `SOC.CLK) begin
        if (`SOC.MemWrite && `SOC.ALUResult == 'hb00) begin
            $display("trigger addr=%h data=%h", `SOC.ALUResult, `SOC.WriteData);
            starts=starts+1;
        end
        if (`SOC.foc_math.busy && `SOC.foc_math.iter < 16) iter=iter+1;
    end
    initial begin
        #20000;
        $display("starts=%0d iterations=%0d x=%0d y=%0d r0=%0d r4=%0d r5=%0d pc=%0d", starts,iter,
            `SOC.foc_math.x, `SOC.foc_math.y, `SOC.ARM1.RF1.RegBank[0],
            `SOC.ARM1.RF1.RegBank[4], `SOC.ARM1.RF1.RegBank[5], `SOC.PC);
    end
endmodule
