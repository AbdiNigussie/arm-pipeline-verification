// Simulation only. Sample stable signals before the two different commit edges.
`timescale 1ns/1ps
module adapter;
    reg clk=0, rst=1, active=0;
    reg [31:0] rom[0:127], ram[0:127];
    wire [31:0] pc, addr, data;
    wire wr;
    integer n, cycles, cut, testno, fd, ok, i, tick;
    wire [31:0] instr = active && (pc < 4*n) ? rom[pc[8:2]] : 32'hf0000000;
    wire [31:0] load = (addr>=512 && addr<1024) ? ram[addr[8:2]] : 32'bx;
    ARM dut(.CLK(clk),.Reset(rst),.Instr(instr),.ReadData(load),.MemWrite(wr),
            .PC(pc),.OpResult(addr),.WriteData(data));
    wire [3:0] flags={dut.CondLogic1.N,dut.CondLogic1.Z,dut.CondLogic1.C,dut.CondLogic1.V};
    wire [1:0] flag_en=dut.CondLogic1.FlagW & {2{dut.CondLogic1.CondEx}};
    always @(posedge clk)
        if (wr && addr>=512 && addr<1024) ram[addr[8:2]] <= data;

    initial begin
        if ($test$plusargs("wave")) begin
            $dumpfile("build/collision.vcd");
            $dumpvars(0,clk,rst,pc,dut.InstrD,dut.InstrE,dut.InstrM,dut.InstrW,
                dut.MCycle1.Start,dut.M_BusyE,dut.M_WA3E,dut.MCycle1.count,
                dut.Mul_Done,dut.RegWriteW,dut.WA3W,dut.ResultW,dut.Real_StallW,
                dut.Final_WE3,dut.Final_WA3,dut.Final_WD3,wr,flags);
        end
        fd=$fopen("build/images.txt","r");
        if (!fd) $fatal(1,"missing program stream");
        testno=0;
        while ($fscanf(fd,"%d %d %d",n,cycles,cut)==3) begin
            if (n>128 || n<1) $fatal(1,"program too long");
            for(i=0;i<n;i=i+1) begin
                ok=$fscanf(fd,"%h",rom[i]);
                if (ok!=1) $fatal(1,"missing word");
            end
            // Cold power-on between independent cases. No deposits within a case.
            active=0; rst=1;
            repeat(6) begin #5; clk=1; #5; clk=0; end
            #1;
            for(i=0;i<15;i=i+1) dut.RF1.RegBank[i]=0;
            for(i=0;i<128;i=i+1) ram[i]=0;
            dut.CondLogic1.N=0; dut.CondLogic1.Z=0;
            dut.CondLogic1.C=0; dut.CondLogic1.V=0;
            active=1; rst=0;
            $display("BEGIN %0d",testno);
            for(tick=0;tick<cycles;tick=tick+1) begin
                if (tick==cut) begin rst=1; active=0; end
                if (tick==cut+3 && cut>=0) rst=0;
                #4;
                // Before posedge: fetch/decode, execute and memory effects.
                $write("C %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h ",
                    pc,instr,dut.InstrD,dut.InstrE,dut.InstrM,dut.Real_StallD,
                    dut.Real_StallE,dut.FlushD,dut.FlushE,dut.BranchTakenD,
                    dut.PCSrcE,dut.CondLogic1.CondEx,flag_en,dut.MCycle1.Start,
                    dut.M_BusyE,dut.M_WA3E,dut.SrcAE,dut.WriteDataE,wr,addr,data,
                    dut.NextPC,dut.MCycle1.state,dut.Real_StallW);
                clk=1; #4;
                // Before negedge: the actual shared write port and post-EX flags.
                $display("%h %h %h %h %h %h %h %h %h %h %h",dut.InstrW,dut.RegWriteW,
                    dut.WA3W,dut.Mul_Done,dut.RF1.WE3,dut.RF1.A3,dut.RF1.WD3,
                    flags,dut.M_BusyE,dut.M_WA3E,pc);
                #1; clk=0; #1;
            end
            $write("END");
            for(i=0;i<15;i=i+1) $write(" %h",dut.RF1.RegBank[i]);
            for(i=0;i<128;i=i+1) $write(" %h",ram[i]);
            $display("");
            testno=testno+1;
        end
        $finish;
    end
endmodule
